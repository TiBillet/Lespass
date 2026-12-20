# laboutik/views.py
# ViewSets DRF pour l'interface de caisse LaBoutik (POS tactile).
# DRF ViewSets for the LaBoutik cash register interface (touch POS).
#
# Authentification : clé API LaBoutik (Discovery / PIN pairing) ou session admin tenant.
# Authentication: LaBoutik API key (Discovery / PIN pairing) or tenant admin session.
#
# CaisseViewSet : données depuis la DB (modèles ORM).
# PaiementViewSet : paiements espèces/CB/NFC depuis la DB (Phase 2 + Phase 3).

import logging
import uuid as uuid_module
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from json import dumps
from types import SimpleNamespace
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import login
from django.db import transaction as db_transaction
from django.template.defaultfilters import floatformat
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.csrf import csrf_exempt
from django_htmx.http import HttpResponseClientRedirect
import segno
from rest_framework import exceptions as exceptions_drf
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection
from django.db.models import (
    Case,
    Exists,
    IntegerField,
    OuterRef,
    Max,
    Min,
    Value,
    When,
    Prefetch,
    Sum,
    Count,
    Q,
)

from fedow_core.exceptions import (
    CarteDejaLiee,
    CarteIntrouvable,
    SoldeInsuffisant,
    UserADejaCarte,
)
from fedow_core.models import Asset, Transaction
from fedow_core.services import (
    AssetService,
    CarteService,
    TransactionService,
    WalletService,
)

# Interop reseau federe (FED) : lecture du solde FED sur le serveur Fedow distant.
# / Federated network interop (FED): reads the FED balance from the remote Fedow server.
from fedow_connect.fedow_api import CarteInconnueDeFedow, FedowAPI
from fedow_connect.models import FedowConfig
from fedow_connect.validators import TransactionValidator

from AuthBillet.models import Wallet
from AuthBillet.utils import get_or_create_user
from django.utils import timezone as dj_timezone

from BaseBillet.models import (
    DUREE_D_UN_PAIEMENT_EN_COURS,
    BrevoConfig,
    CategorieProduct,
    Configuration,
    Event,
    GhostConfig,
    LigneArticle,
    Membership,
    Price,
    PriceSold,
    Product,
    SaleOrigin,
    PaymentMethod,
    Ticket,
    Tva,
)
from BaseBillet.models_vente import Reglement, Vente
from BaseBillet.permissions import HasLaBoutikAccess, HasLaBoutikTerminalAccess
from BaseBillet.services_vente import (
    NOM_JETONS_CADEAU_REPRIS_AU_VIDAGE,
    EgaliteDeVenteRompue,
    ajouter_article,
    ajouter_reglement,
    appliquer_le_paiement_a_un_article,
    calculer_montants_article,
    obtenir_ou_creer_produit_vendu,
    ouvrir_vente,
    tarif_vendu_d_un_produit_systeme,
)
from QrcodeCashless.models import CarteCashless
from QrcodeCashless.services import (
    CarteDUnLieuNonMigre,
    FedowInjoignable,
    trouver_ou_rapatrier_la_carte,
)
# La cloture unique du lieu (la J) et sa presentation. Les telechargements et
# l'envoi du rapport sont dans l'admin, jamais a la caisse.
# / The venue's single closure (J) and its presentation. Downloads: admin only.
from comptabilite.models import ClotureCaisse as ClotureCaisseUnique
from comptabilite.presentation import (
    codes_des_moyens_dans_l_ordre,
    euros_a_la_francaise,
    lignes_du_tiroir,
    montant_a_la_francaise_dans_l_unite,
    quantite_au_poids_a_la_francaise,
    quantite_lisible,
    sections_pour_affichage,
)
from comptabilite.tasks import (
    creer_la_cloture_journaliere_de_la_caisse,
    demander_l_email_automatique_si_configure,
    existe_une_avance_non_cloturee,
)
from laboutik.models import (
    CartePrimaire,
    LaboutikConfiguration,
    PointDeVente,
    ResponsableCaisse,
    carte_primaire_la_plus_ancienne_du_lieu,
    responsable_de_la_carte,
    responsables_choisissables_dans_la_liste,
    Table,
    CorrectionPaiement,
    ImpressionLog,
    SortieCaisse,
    HistoriqueFondDeCaisse,
)
from laboutik.services_table import (
    AdditionDejaReglee,
    AdditionModifiee,
    TableAvecUnSoldeDu,
    TableDefinitive,
    articles_panier_de_l_addition,
    cloturer_l_addition,
    envois_a_reimprimer_de_la_table,
    l_addition_a_change_depuis_sa_lecture,
    l_envoi_demande_une_preparation,
    noms_des_imprimantes_desactivees,
    ouvrir_l_addition_de_la_table,
    produit_demande_une_preparation,
    raison_du_refus_d_un_article_de_table,
    reprendre_la_vente_de_l_addition,
    resume_de_l_addition,
    supprimer_la_table,
    vente_de_l_addition_de_la_table,
    montants_du_partage_de_la_vente,
    additions_de_tables_non_encaissees,
    abandonner_les_additions_ouvertes,
)
from laboutik.services_addition_partagee import (
    FACON_ARTICLES,
    FACON_MONTANT,
    FACON_RESTE,
    FACONS_D_UNE_PART,
    MOYENS_D_UNE_PART,
    PartRefusee,
    additions_partagees_en_cours,
    articles_du_partage_de_la_vente,
    articles_du_partage_du_panier,
    articles_panier_de_la_vente,
    enregistrer_les_unites_payees,
    montant_des_unites_choisies,
    ouvrir_l_addition_du_panier,
    repartir_le_reste_offert,
    ventes_partagees_du_comptoir,
)
from laboutik.services_ventes_en_pause import (
    ouvrir_la_vente_en_pause,
    reprendre_la_vente_en_pause,
    supprimer_la_vente_en_pause,
    supprimer_toutes_les_ventes_en_pause,
    ventes_en_pause,
    ventes_en_pause_du_lieu,
)
from comptabilite.rapport import (
    CLE_SANS_POINT_DE_VENTE,
    MODE_SERVICE,
    MOYENS_CASHLESS,
    RapportDesVentes,
    heure_de_la_premiere_avance_non_cloturee,
    nom_du_moyen_de_paiement,
    quantite_en_nombre_d_articles,
)
from laboutik.affichage_des_ventes import (
    articles_de_la_vente_pour_l_affichage,
    badge_de_la_nature_d_une_vente,
    lignes_de_la_liste_des_ventes,
    nom_d_une_monnaie_de_points_introuvable,
    nom_de_l_unite_de_la_vente,
    noms_des_monnaies_des_ventes,
    phrase_d_une_vente_derivee,
    reglements_nets_de_la_vente,
    reglements_pour_l_affichage,
)
from laboutik.printing.formatters import formatter_ticket_cloture, formatter_ticket_x
from laboutik.historique_admin import (
    AJOUT,
    noter_dans_l_historique_de_l_admin,
)
from laboutik.plan_comptable import (
    METHODES_CAISSE_DES_RECHARGES,
    CompteComptableManquant,
    ConsigneRembourseeManquante,
    compte_pour_produit,
    comptes_du_plan_par_defaut_du_lieu,
    taux_de_tva_du_produit,
)
from laboutik.printing.tasks import imprimer_async, imprimer_commande
from laboutik.serializers import (
    ClientIdentificationSerializer,
    OffrirLeResteSerializer,
    CartePrimaireSerializer,
    OuvertureParResponsableSerializer,
    PanierSerializer,
    ClotureSerializer,
    PanneauArticleCategorieSerializer,
    PanneauArticleCouleurSerializer,
    PanneauArticleIconeSerializer,
    PanneauArticleNouveauPointDeVenteSerializer,
    PanneauArticleNouvelleCategorieSerializer,
    PanneauArticleTarifSerializer,
    PanneauArticleNouveauTarifSerializer,
    PanneauQuantiteCompteeSerializer,
    RechargeMontantLibreSerializer,
    AppuiZoneRechargeClientSerializer,
    SaisieQuantiteStockSerializer,
    TYPES_DE_STOCK_DU_PANNEAU,
    UNITES_DE_SAISIE_PAR_UNITE_DE_STOCK,
    categories_proposees_dans_le_panneau,
    AjoutArticleAuPointDeVenteSerializer,
    filtre_des_articles_modifiables_depuis_la_caisse,
    l_article_se_modifie_depuis_la_caisse,
    CategorieModifierSerializer,
    articles_ajoutables_au_point_de_vente,
    OrdreDesCategoriesSerializer,
    OrdreDesProduitsSerializer,
)
from laboutik.ordre_affichage import (
    redistribuer_les_places_des_categories,
    redistribuer_les_places_des_produits,
)
from laboutik.reports import MOYENS_HORS_ARGENT
from laboutik.permissions import (
    ACTIONS_DE_L_ECRAN_D_OUVERTURE,
    HasResponsableCaisseEnSession,
)
from laboutik.carte_primaire_ancien_fedow import (
    declarer_la_carte_primaire_a_l_ancien_fedow,
)
from laboutik.session_caisse import (
    fermer_la_session_de_caisse,
    ouvrir_la_session_de_caisse,
    responsable_de_la_session,
)
from inventaire.models import (
    Stock,
    TypeMouvement,
    UniteStock,
    stock_suivi_du_produit_ou_none,
)
from inventaire.serializers import MouvementRapideSerializer
from inventaire.services import StockService
from wsocket.broadcast import (
    broadcast_stock_update,
    donnees_badge_stock,
    prevenir_les_caisses_que_les_articles_ont_change,
)
from laboutik.validation_des_lignes import (
    encaisser_et_valider,
    etat_du_stock_a_la_caisse,
    prevenir_les_caisses_du_stock_reserve,
    quantite_disponible_a_la_caisse,
    quantites_reservees_par_produit,
)
from laboutik.integrity import (
    calculer_hmac,
    obtenir_previous_hmac,
    calculer_total_ht,
    vente_couverte_par_cloture,
)
from TiBillet.identifiants_pour_les_logs import carte_courte, uuid_court


# --------------------------------------------------------------------------- #
#  Constantes                                                                  #
# --------------------------------------------------------------------------- #

# Devise utilisée pour l'affichage des prix
# Currency used for price display
CURRENCY_DATA = {"cc": "EUR", "symbol": "€", "name": "European Euro"}

# Traduction des codes de moyens de paiement pour l'affichage
# Payment method code translations for display
PAYMENT_METHOD_TRANSLATIONS = {
    "nfc": _("cashless"),
    "espece": _("espèce"),
    "carte_bancaire": _("carte bancaire"),
    "CH": _("chèque"),
    "gift": _("cadeau"),
    "mix": _("paiement mixte"),
    "": _("inconnu"),
}

# Catégories de repli quand un produit n'a pas de categorie_pos.
# Une adhesion sans categorie va dans « Adhésions », le reste dans « Divers ».
# Chacune a son bouton de filtre dans la caisse, s'il y a des articles dedans
# (voir _construire_donnees_categories).
# gettext_lazy et pas _ : ces dicts sont crees au chargement du module.
# _ (gettext) figerait la langue du demarrage.
# / Fallback categories for products without categorie_pos. Lazy translation:
#   these dicts are built at import time.
CATEGORIE_PAR_DEFAUT = {
    "id": "default",
    "name": gettext_lazy("Divers"),
    "icon": "category",
    "icone_type": "ms",
    "couleur_backgr": "#FFFFFF",
    "couleur_texte": "#333333",
}
CATEGORIE_ADHESIONS_PAR_DEFAUT = {
    "id": "adhesions",
    "name": gettext_lazy("Adhésions"),
    "icon": "card_membership",
    "icone_type": "ms",
    "couleur_backgr": "#FFFFFF",
    "couleur_texte": "#333333",
}

# Coupures standard pour la ventilation de sortie de caisse.
# Liste de tuples (valeur_centimes, label_affichage).
# / Standard denominations for cash withdrawal breakdown.
# List of tuples (value_in_cents, display_label).
COUPURES_CENTIMES = [
    (50000, "500 €"),
    (20000, "200 €"),
    (10000, "100 €"),
    (5000, "50 €"),
    (2000, "20 €"),
    (1000, "10 €"),
    (500, "5 €"),
    (200, "2 €"),
    (100, "1 €"),
    (50, "0,50 €"),
    (20, "0,20 €"),
    (10, "0,10 €"),
]

# Version pour le template (liste de dicts pour boucle {% for %})
# / Template-friendly version (list of dicts for {% for %} loop)
_COUPURES_POUR_TEMPLATE = [
    {"centimes": centimes, "label": label, "cle_post": f"coupure_{centimes}"}
    for centimes, label in COUPURES_CENTIMES
]

# Regroupement par paires pour l'affichage en 4 colonnes (2 coupures par ligne).
# Paires adjacentes : (500€, 200€), (100€, 50€), (20€, 10€), (5€, 2€), (1€, 0,50€), (0,20€, 0,10€)
# / Paired grouping for 4-column display (2 denominations per row).
_COUPURES_PAIRES_POUR_TEMPLATE = [
    (_COUPURES_POUR_TEMPLATE[i], _COUPURES_POUR_TEMPLATE[i + 1])
    for i in range(0, len(_COUPURES_POUR_TEMPLATE), 2)
]

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
#  Fonctions utilitaires — état, articles, catégories                         #
#  Utility functions — state, articles, categories                            #
# --------------------------------------------------------------------------- #


def _lire_version():
    """
    Lit le numero de version depuis le fichier VERSION a la racine du projet.
    Format attendu : VERSION=X.Y.Z sur la premiere ligne.
    Retourne la version ou '?' si le fichier est introuvable.
    / Reads the version number from the VERSION file at the project root.
    Expected format: VERSION=X.Y.Z on the first line.
    Returns the version or '?' if the file is not found.

    LOCALISATION : laboutik/views.py
    """
    try:
        chemin_version = settings.BASE_DIR / "VERSION"
        with open(chemin_version, "r") as fichier:
            for ligne in fichier:
                ligne = ligne.strip()
                if ligne.startswith("VERSION="):
                    return ligne.split("=", 1)[1]
    except FileNotFoundError:
        pass
    return "?"


def _construire_state(point_de_vente=None, responsable=None, user=None):
    """
    Construit le dictionnaire "state" à chaque requête.
    Builds the "state" dictionary on each request.

    Le state est lu côté client (JS) via stateJson pour piloter l'interface.
    State is read client-side (JS) via stateJson to drive the interface.

    :param point_de_vente: le PV affiche, si on est sur l'interface caisse
    :param responsable: le ResponsableCaisse de la session, ou None (écran d'ouverture, pas encore de responsable)
    :param user: l'utilisateur de la requete — sert a trouver l'imprimante du terminal
    """
    config = Configuration.get_solo()
    state = {
        "version": _lire_version(),
        "place": {
            "name": config.organisation,
            # Placeholder — sera remplacé par fedow_core en Phase 3
            # Placeholder — will be replaced by fedow_core in Phase 3
            "monnaie_name": "Monnaie locale",
        },
        "demo": {
            "active": getattr(settings, "DEMO", False),
            "tags_id": [
                {"tag_id": settings.DEMO_TAGID_CM, "name": _("Carte primaire")},
                {"tag_id": settings.DEMO_TAGID_CLIENT1, "name": _("Carte client 1")},
                {"tag_id": settings.DEMO_TAGID_CLIENT2, "name": _("Carte client 2")},
                {"tag_id": settings.DEMO_TAGID_CLIENT3, "name": _("Carte client 3")},
                {"tag_id": settings.DEMO_TAGID_CLIENT4, "name": _("Carte inconnue")},
                {"tag_id": settings.DEMO_TAGID_CM_CARTE_SEULE, "name": _("Carte primaire (carte seule)")},
                {"tag_id": settings.DEMO_TAGID_CM_BENEVOLE, "name": _("Carte primaire bénévole")},
                {"tag_id": settings.DEMO_TAGID_CM_SANS_COMPTE, "name": _("Carte primaire sans compte")},
            ],
        },
    }

    # Enrichir avec les propriétés du point de vente (si fourni).
    # Ces champs ne sont pertinents que sur l'interface POS, pas sur la page d'attente.
    # Enrich with point of sale properties (if provided).
    if point_de_vente is not None:
        state["uuid_pv"] = str(point_de_vente.uuid)
        state["comportement"] = point_de_vente.comportement
        state["afficher_les_prix"] = point_de_vente.afficher_les_prix
        state["accepte_especes"] = point_de_vente.accepte_especes
        state["accepte_carte_bancaire"] = point_de_vente.accepte_carte_bancaire
        state["accepte_cheque"] = point_de_vente.accepte_cheque
        state["accepte_commandes"] = point_de_vente.accepte_commandes
        state["service_direct"] = point_de_vente.service_direct
        state["monnaie_principale_name"] = "TestCoin"
        # passageModeGerant : autorise le caissier à basculer en mode gérant
        # passageModeGerant: allows the cashier to switch to manager mode
        state["passageModeGerant"] = True
        state["mode_gerant"] = (
            responsable.edit_mode if responsable is not None else False
        )

    # --- Le canal d'impression de CE terminal ---
    #
    # C'est cette valeur qui dit a la tablette a quel canal WebSocket s'abonner pour
    # recevoir ses tickets : ws/printer/<uuid>/ (laboutik/static/js/manageSunmiPrint.js).
    #
    # ELLE DOIT ETRE PRESENTE SUR TOUTES LES PAGES, y compris l'ecran d'attente de la carte
    # primaire. L'application Android ouvre son WebSocket une seule fois, au demarrage
    # (evenement `deviceready` de Cordova), et la premiere page qu'elle affiche est cet
    # ecran d'attente. Si l'imprimante n'y figurait pas, aucun canal ne serait ouvert, et
    # plus rien ne s'imprimerait de toute la session.
    # / This tells the tablet which WebSocket channel to subscribe to for its tickets.
    # IT MUST BE ON EVERY PAGE, including the primary-card waiting screen: the Android app
    # opens its WebSocket once, at startup (Cordova `deviceready`), and that screen is the
    # first page it shows. Without it, no channel would ever be opened.
    #
    # Vide quand il n'y a rien a imprimer : navigateur d'un gestionnaire (pas un terminal),
    # terminal sans imprimante, ou imprimante desactivee.
    # / Empty when there is nothing to print.
    printer_de_ce_terminal = imprimante_du_terminal(user)
    state["printer"] = {
        # Le PK de Printer s'appelle `uuid`, pas `id`.
        # / Printer's primary key is named `uuid`, not `id`.
        "uuid": str(printer_de_ce_terminal.uuid),
        "name": printer_de_ce_terminal.name,
    } if printer_de_ce_terminal else None

    return state


def _formater_stock_lisible(quantite, unite):
    """
    Formate la quantité de stock en texte lisible pour la tuile POS.
    / Formats the stock quantity as human-readable text for the POS tile.

    Règles / Rules:
      - UN (pièces / units) : "3", "0", "-2"
      - CL (centilitres) : >= 100 → "1.5 L" ou "1 L" ; < 100 → "50 cl"
      - GR (grammes / grams) : >= 1000 → "1.2 kg" ou "1 kg" ; < 1000 → "800 g"
    """
    if unite == "UN":
        return str(quantite)

    if unite == "CL":
        if quantite >= 100:
            litres = quantite / 100
            if litres == int(litres):
                return f"{int(litres)} L"
            return f"{litres:g} L"
        return f"{quantite} cl"

    if unite == "GR":
        if quantite >= 1000:
            kg = quantite / 1000
            if kg == int(kg):
                return f"{int(kg)} kg"
            return f"{kg:g} kg"
        return f"{quantite} g"

    # Fallback — unite inconnue / unknown unit
    return str(quantite)


def _messages_d_erreur_du_serializer(serializer):
    """
    Les messages d'erreur d'un serializer invalide, en une seule phrase.
    / The error messages of an invalid serializer, as one sentence.

    LOCALISATION : laboutik/views.py

    Le message vient toujours du serializer : une seule source par erreur.
    Utilise par les écrans du panneau article (ArticlePanelViewSet).
    / Messages always come from the serializer: one source per error.

    :param serializer: serializer DRF sur lequel is_valid() a renvoyé False
    :return: str
    """
    messages_erreur = []
    for erreurs_du_champ in serializer.errors.values():
        for erreur in erreurs_du_champ:
            messages_erreur.append(str(erreur))
    return " ".join(messages_erreur)


def _build_stock_context(
    product, stock, message_feedback=None, erreur_feedback=None, unite_choisie=None
):
    """
    Construit le contexte pour le template article_panel_stock.html.
    Convertit les unités de base en unités pratiques pour l'affichage.
    / Builds context for article_panel_stock.html template.
    Converts base units to practical units for display.

    LOCALISATION : laboutik/views.py

    :param unite_choisie: unité cochée lors de la dernière action (ex : "kg").
        Elle reste cochée après l'envoi. None = unité de base.
    """
    quantite_lisible = _formater_stock_lisible(stock.quantite, stock.unite)
    seuil_lisible = ""
    if stock.seuil_alerte is not None:
        seuil_lisible = _formater_stock_lisible(stock.seuil_alerte, stock.unite)

    # Déterminer l'unité pratique pour le champ de saisie
    # / Determine practical unit for the input field
    unite_saisie_map = {
        "UN": _("pièces"),
        "CL": "cl",
        "GR": "g",
    }
    unite_saisie = unite_saisie_map.get(stock.unite, stock.unite)

    # Boutons d'unité (g/kg ou cl/L). Liste vide pour un stock en pièces.
    # Une unité cochée inconnue (ou absente) revient à l'unité de base.
    # / Unit buttons (g/kg or cl/L). Empty list for a stock in pieces.
    choix_unites_saisie = list(
        UNITES_DE_SAISIE_PAR_UNITE_DE_STOCK.get(stock.unite, {}).keys()
    )
    if choix_unites_saisie and unite_choisie not in choix_unites_saisie:
        unite_choisie = choix_unites_saisie[0]

    # Déterminer l'état du stock / Determine stock state
    if stock.est_en_rupture():
        etat = "rupture"
    elif stock.est_en_alerte():
        etat = "alerte"
    else:
        etat = "ok"

    # Derniers mouvements manuels (pas les ventes/debits auto)
    # / Recent manual movements (not auto sales/meter debits)
    from inventaire.models import MouvementStock, TypeMouvement as TM

    derniers_mouvements = (
        MouvementStock.objects.filter(stock=stock)
        .exclude(type_mouvement__in=[TM.VE, TM.DM])
        .select_related("cree_par")
        .order_by("-cree_le")[:5]
    )

    return {
        "product": product,
        "stock": stock,
        "quantite_lisible": quantite_lisible,
        "seuil_lisible": seuil_lisible,
        "unite_saisie": unite_saisie,
        "choix_unites_saisie": choix_unites_saisie,
        "unite_choisie": unite_choisie,
        "etat": etat,
        "derniers_mouvements": derniers_mouvements,
        "message_feedback": message_feedback,
        "erreur_feedback": erreur_feedback,
    }


def _charger_events_billetterie():
    """
    Charge tous les events futurs avec annotations et prefetch en 3 requêtes max.
    Loads all future events with annotations and prefetch in max 3 queries.

    LOCALISATION : laboutik/views.py

    Retourne (events_list, compteur_tickets_par_price) :
    - events_list : liste d'Event annotés (nb_tickets_valides, nb_en_cours_achat)
      avec produits publiés et prix EUR pré-chargés (to_attr).
    - compteur_tickets_par_price : dict {(event_pk, price_pk): nb_tickets}
      pour les tarifs ayant un stock (jauge par tarif).
    / Returns (events_list, ticket_counts_per_price):
    - events_list: list of annotated Events with prefetched published products + EUR prices.
    - ticket_counts_per_price: dict {(event_pk, price_pk): ticket_count}
      for prices with a stock limit (per-rate gauge).
    """
    now = dj_timezone.now()

    # 1 requête : events annotés avec compteurs tickets
    # / 1 query: events annotated with ticket counters
    events_qs = (
        Event.objects.filter(
            published=True,
            archived=False,
            datetime__gte=now - timedelta(days=1),
        )
        .annotate(
            nb_tickets_valides=Count(
                "reservation__tickets",
                filter=Q(
                    reservation__tickets__status__in=[
                        Ticket.NOT_SCANNED,
                        Ticket.SCANNED,
                    ]
                ),
                distinct=True,
            ),
            nb_en_cours_achat=Count(
                "reservation__tickets",
                filter=Q(
                    reservation__tickets__status__in=[
                        Ticket.CREATED,
                        Ticket.NOT_ACTIV,
                    ],
                    reservation__datetime__gt=now - DUREE_D_UN_PAIEMENT_EN_COURS,
                ),
                distinct=True,
            ),
        )
        .prefetch_related(
            # Prefetch imbriqué : produits publiés → prix EUR publiés
            # / Nested prefetch: published products → published EUR prices
            Prefetch(
                "products",
                queryset=Product.objects.filter(publish=True)
                .select_related("categorie_pos")
                .prefetch_related(
                    Prefetch(
                        "prices",
                        queryset=Price.objects.filter(
                            publish=True, asset__isnull=True
                        ).order_by("order"),
                        to_attr="prix_euros",
                    )
                ),
                to_attr="produits_publies",
            )
        )
        .order_by("datetime")
    )

    # Évaluer le queryset pour pouvoir itérer 2 fois (articles + catégories)
    # / Evaluate queryset so we can iterate twice (articles + categories)
    events_list = list(events_qs)

    # Collecter les (event_pk, price_pk) qui ont un stock (jauge par tarif)
    # / Collect (event_pk, price_pk) pairs that have a stock limit (per-rate gauge)
    event_pks_avec_stock = set()
    price_pks_avec_stock = set()
    for event in events_list:
        for product in event.produits_publies:
            for price in product.prix_euros:
                if price.stock is not None and price.stock > 0:
                    event_pks_avec_stock.add(event.pk)
                    price_pks_avec_stock.add(price.pk)

    # 1 requête batch : compteurs tickets par (event, price) pour les tarifs avec stock
    # / 1 batch query: ticket counts per (event, price) for prices with stock
    compteur_tickets_par_price = {}
    if price_pks_avec_stock:
        rows = (
            Ticket.objects.filter(
                reservation__event__pk__in=event_pks_avec_stock,
                pricesold__price__pk__in=price_pks_avec_stock,
                status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED],
            )
            .values("reservation__event", "pricesold__price")
            .annotate(nb=Count("pk"))
        )
        compteur_tickets_par_price = {
            (row["reservation__event"], row["pricesold__price"]): row["nb"]
            for row in rows
        }

    return events_list, compteur_tickets_par_price


def _tarifs_vendables_a_la_caisse():
    """
    Les tarifs que la caisse sait vendre, les euros d'abord.
    / The prices the POS can sell, euros first.

    LOCALISATION : laboutik/views.py

    - un tarif en euros (sans monnaie) ;
    - OU un tarif en points ou en temps (monnaie FID ou TIM, active, non
      archivee). Les monnaies fiduciaires (TLF, TNF, FED) ne sont jamais un
      prix : elles servent a payer, par la cascade.
    Sans les tarifs faits pour le paiement en ligne (paiement recurrent,
    validation manuelle) : la caisse ne sait pas faire ces parcours.

    Un tarif « en euros » n'a pas de monnaie ET n'est pas coche « non
    fiduciaire » : un tarif coche sans monnaie choisie n'est ni en euros ni en
    points, il n'est pas vendu.

    Les euros d'abord, puis l'ordre d'affichage (entre euros, et entre tarifs en
    points) : le premier tarif sert de tarif par defaut (prix de la tuile,
    ancien format de panier sans price_uuid).

    Appelee par / Called by : _construire_donnees_articles(),
    _extraire_articles_du_panier().
    """
    tarif_en_euros = Q(asset__isnull=True, non_fiduciaire=False)
    tarif_en_points_ou_en_temps = Q(
        non_fiduciaire=True,
        asset__category__in=[Asset.TIM, Asset.FID],
        asset__active=True,
        asset__archive=False,
    )
    return (
        Price.objects.filter(
            tarif_en_euros | tarif_en_points_ou_en_temps,
            publish=True,
            recurring_payment=False,
            manual_validation=False,
        )
        .select_related("asset")
        .annotate(
            # 0 pour un tarif en euros, 1 pour un tarif en points : les euros
            # passent devant, puis `order` departage, quelle que soit la monnaie.
            # / 0 for euros, 1 for points: euros first, then `order`.
            rang_de_la_monnaie=Case(
                When(asset__isnull=True, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            )
        )
        .order_by("rang_de_la_monnaie", "order")
    )


def _unite_du_tarif(tarif):
    """
    L'unite a afficher a cote du prix d'un tarif : le nom de sa monnaie
    (« Points fidélité », « Temps ») pour un tarif en points ou en temps, le
    symbole € sinon.
    / The unit shown next to a price: currency name for points/time, € otherwise.

    LOCALISATION : laboutik/views.py

    :param tarif: Price (avec son asset charge par select_related)
    :return: str
    """
    if not _tarif_est_en_points(tarif):
        return CURRENCY_DATA["symbol"]
    if tarif.asset_id is None:
        return str(_("Points ou temps"))
    return tarif.asset.name


def _initiales_de_la_monnaie(nom_de_la_monnaie):
    """
    Les initiales d'un nom de monnaie, pour la place reduite d'une tuile :
    « Points fidélité » → « PF », « Temps » → « T ».
    Deux monnaies peuvent avoir les memes initiales (« Points fidélité »,
    « Points festival ») : la tuile porte le nom complet en infobulle (<abbr>).
    / Initials of a currency name, for the small space of a tile. The full name
      is the tile tooltip.

    LOCALISATION : laboutik/views.py

    :param nom_de_la_monnaie: str
    :return: str
    """
    initiales = ""
    for mot in nom_de_la_monnaie.split():
        initiales += mot[0].upper()
    return initiales


def _retirer_les_tarifs_en_points_non_vendables(produit):
    """
    Un tarif en points ne se vend que sur un article de vente ou une adhesion :
    sur tout autre produit (recharge, consigne...), on le retire de
    `produit.prix_euros`. L'admin refuse ce cas ; la caisse le refuse aussi,
    pour un tarif ecrit en base par un autre chemin (API, script).
    / A points price only sells on a sale item or a membership: removed otherwise.

    LOCALISATION : laboutik/views.py

    :param produit: Product dont `prix_euros` vient de _tarifs_vendables_a_la_caisse()
    """
    produit_est_une_vente = produit.methode_caisse == Product.VENTE
    produit_est_une_adhesion = produit.categorie_article == Product.ADHESION
    if produit_est_une_vente or produit_est_une_adhesion:
        return

    tarifs_en_euros_seulement = []
    for tarif in produit.prix_euros:
        if not _tarif_est_en_points(tarif):
            tarifs_en_euros_seulement.append(tarif)
    produit.prix_euros = tarifs_en_euros_seulement


def _construire_donnees_articles(
    point_de_vente_instance, events_billetterie=None, afficher_les_recharges=False
):
    """
    Construit la liste de dicts articles au format attendu par les templates.
    Builds the list of article dicts in the format expected by templates.

    LOCALISATION : laboutik/views.py

    Chaque produit doit avoir au moins un tarif vendable a la caisse (voir
    _tarifs_vendables_a_la_caisse). Les produits sans tarif sont ignorés.
    Each product must have at least one POS-sellable price. Products without a
    price are skipped.

    :param afficher_les_recharges: True si la carte primaire du caissier est en
        « mode recharge ». Sinon, les tuiles de recharge ne sont pas construites.
        / True when the cashier's primary card is in top-up mode.

    """
    # Prefetch filtré : les tarifs vendables a la caisse, les euros d'abord.
    # Le .filter() dans la boucle utiliserait une nouvelle requête par produit (N+1).
    # Avec Prefetch(queryset=...), Django charge tout en 1 requête et filtre en mémoire.
    # L'attribut garde le nom « prix_euros » : il contient aussi les tarifs en
    # points ou en temps, mais toujours APRES les tarifs en euros.
    # / Filtered prefetch: POS-sellable prices, euros first. The attribute keeps
    #   the name "prix_euros": it also holds points/time prices, after the euros.
    prix_euros_prefetch = Prefetch(
        "prices",
        queryset=_tarifs_vendables_a_la_caisse(),
        to_attr="prix_euros",
    )

    # Produits du M2M du PV : articles POS (methode_caisse) OU adhesions (categorie_article)
    # Les adhesions n'ont pas forcement de methode_caisse, elles sont identifiees par categorie_article.
    # / POS M2M products: POS articles (methode_caisse) OR memberships (categorie_article)
    # Memberships don't necessarily have methode_caisse, identified by categorie_article.
    produits = list(
        point_de_vente_instance.products.filter(
            Q(methode_caisse__isnull=False) | Q(categorie_article=Product.ADHESION)
        )
        .select_related("categorie_pos", "stock_inventaire", "asset")
        .prefetch_related(prix_euros_prefetch)
        .order_by("poids", "name")
    )

    # Stock reserve par les ventes en attente (additions, pauses) : une seule requete.
    # Les tuiles montrent le stock DISPONIBLE (laboutik/validation_des_lignes.py).
    # / Stock reserved by pending sales, one query. Tiles show AVAILABLE stock.
    quantites_reservees = quantites_reservees_par_produit(
        [produit.uuid for produit in produits]
    )

    articles = []
    for product in produits:
        # Recharge temps desactivee : ne jamais afficher un produit TM.
        # Il n'est plus dans METHODES_RECHARGE, donc sans ce filtre il
        # s'afficherait comme un article normal, paye en euros.
        # / Time top-up disabled: never show a TM product (it would look like
        # a normal paid item since it is no longer in METHODES_RECHARGE).
        if product.methode_caisse == Product.RECHARGE_TEMPS:
            continue

        # Produits de recharge : pas de tuile si le caissier n'a pas le droit de
        # recharger, ou si l'Asset lie manque, est archive ou inactif.
        # / Top-up products: no tile without the top-up right, or without an
        #   active, non-archived linked Asset.
        if product.methode_caisse in METHODES_RECHARGE:
            if not afficher_les_recharges:
                continue
            if (
                product.asset is None
                or product.asset.archive
                or not product.asset.active
            ):
                continue

        _retirer_les_tarifs_en_points_non_vendables(product)

        # Premier tarif : un tarif en euros s'il y en a un (tri du Prefetch)
        # / First price: a euro price if there is one (Prefetch ordering)
        if not product.prix_euros:
            continue
        prix_obj = product.prix_euros[0]

        prix_en_centimes = int(round(prix_obj.prix * 100))

        # Un retour de consigne affiche le prix du gobelet qu'il rembourse, jamais le
        # sien : la tuile doit annoncer ce que la caisse rendra vraiment.
        # Quand la caisse ne sait pas calculer ce prix (pas de consigne reliée, ou
        # gobelet sans tarif en euros vendable), le retour n'a PAS de tuile. La vente
        # reste refusée en plus, si un panier l'envoie quand même
        # (_extraire_articles_du_panier).
        # / A deposit return shows the cup's price, never its own. When that price
        #   cannot be computed, the return has NO tile.
        prix_de_la_consigne_remboursee_en_centimes = None
        if product.methode_caisse == Product.RETOUR_CONSIGNE:
            try:
                prix_de_la_consigne_remboursee_en_centimes = (
                    _prix_de_la_consigne_remboursee_en_centimes(product)
                )
            except ValueError:
                continue
        if prix_de_la_consigne_remboursee_en_centimes is not None:
            prix_en_centimes = prix_de_la_consigne_remboursee_en_centimes

        # Catégorie POS du produit (ou catégorie par défaut)
        # Product POS category (or default category)
        categorie_pos = product.categorie_pos
        if categorie_pos is not None:
            # Nom d'icone Material Symbols (selecteur de l'admin : ICON_POS)
            # / Material Symbols icon name (admin picker: ICON_POS)
            icone_cat_brute = categorie_pos.icon or ""
            icone_type_cat = "ms" if icone_cat_brute else ""
            categorie_dict = {
                "id": str(categorie_pos.uuid),
                "name": categorie_pos.name,
                "icon": icone_cat_brute,
                "icone_type": icone_type_cat,
                "couleur_backgr": categorie_pos.couleur_fond or "#17a2b8",
                "couleur_texte": categorie_pos.couleur_texte,
            }
        elif product.categorie_article == Product.ADHESION:
            categorie_dict = CATEGORIE_ADHESIONS_PAR_DEFAUT
        else:
            categorie_dict = CATEGORIE_PAR_DEFAUT

        # Image du produit (thumbnail med)
        # Product image (med thumbnail)
        url_image = None
        if product.img:
            try:
                url_image = product.img.med.url
            except Exception:
                url_image = None

        # Multi-tarif : le produit a plusieurs prix OU un prix libre.
        # On inclut tous les tarifs dans les data pour le JS côté client.
        # Multi-rate: product has multiple prices OR a free price.
        # Include all rates in data for client-side JS.
        est_adhesion = product.categorie_article == Product.ADHESION
        a_prix_libre = any(p.free_price for p in product.prix_euros)
        # Poids/mesure : au moins un tarif nécessite la saisie d'une quantité (vente au poids/volume).
        # On force l'ouverture de l'overlay (multi_tarif=True) même si un seul tarif.
        # / Weight-based: at least one price requires quantity input (sold by weight/volume).
        # Force overlay opening (multi_tarif=True) even with a single price.
        a_poids_mesure = any(p.poids_mesure for p in product.prix_euros)
        multi_tarif = len(product.prix_euros) > 1 or a_prix_libre or a_poids_mesure

        tarifs = []
        if multi_tarif:
            for p in product.prix_euros:
                # Un retour de consigne relié : chaque tarif rend le prix du gobelet.
                # / A linked deposit return: every price gives back the cup's price.
                if prix_de_la_consigne_remboursee_en_centimes is not None:
                    prix_du_tarif_en_centimes = prix_de_la_consigne_remboursee_en_centimes
                else:
                    prix_du_tarif_en_centimes = int(round(p.prix * 100))
                tarifs.append(
                    {
                        "price_uuid": str(p.uuid),
                        "name": p.name,
                        "prix_centimes": prix_du_tarif_en_centimes,
                        # Unite du prix (tuile, popup des tarifs, panier)
                        # / Price unit (tile, rate popup, cart)
                        "unite_label": _unite_du_tarif(p),
                        # Tuile : les initiales de la monnaie (place reduite)
                        # / Tile: the currency initials (small space)
                        "unite_courte": _initiales_de_la_monnaie(_unite_du_tarif(p)),
                        "est_en_points": _tarif_est_en_points(p),
                        "free_price": p.free_price,
                        "poids_mesure": p.poids_mesure,
                        # Quantite de stock retiree par unite vendue (ex : 50 cl).
                        # Lue par la garde stock au clic (articles.js).
                        # / Stock quantity removed per unit sold. Read by the click stock guard.
                        "contenance": p.contenance or 1,
                        "unite_saisie_label": "",  # sera enrichi ci-dessous / will be enriched below
                        "prix_reference_label": "",  # sera enrichi ci-dessous / will be enriched below
                        "subscription_label": p.get_subscription_type_display()
                        if hasattr(p, "get_subscription_type_display")
                        else "",
                    }
                )

        # --- Enrichissement poids/mesure : unités de saisie et labels de prix de référence ---
        # Déterminé à partir du Stock lié (unite GR → grammes/kg, CL → centilitres/litres).
        # On enrichit aussi les tarifs avec stock_disponible et autoriser_hors_stock
        # pour la garde JS au pave numerique (bug 8).
        # / Weight-based enrichment: input units and reference price labels.
        # We also enrich the tariffs with stock_disponible and autoriser_hors_stock
        # for the JS guard on the numpad (bug 8).
        unite_saisie_label = "g"
        prix_reference_label = "/kg"
        stock_disponible_pm = None
        autoriser_hors_stock_pm = True
        if a_poids_mesure:
            try:
                # L'unité se lit même sur un stock non suivi (actif=False) :
                # elle dit si l'article se vend en kg ou en L.
                # La quantité et le blocage ne comptent que si le stock est suivi.
                # / The unit is read even on an untracked stock; quantity and
                # blocking only count when the stock is tracked.
                stock_du_produit_pm = product.stock_inventaire
                if stock_du_produit_pm.actif:
                    # Le stock disponible : le stock reel moins le stock reserve.
                    # / Available stock: real stock minus reserved stock.
                    stock_disponible_pm = quantite_disponible_a_la_caisse(
                        stock_du_produit_pm, quantites_reservees
                    )
                    autoriser_hors_stock_pm = (
                        stock_du_produit_pm.autoriser_vente_hors_stock
                    )
                if stock_du_produit_pm.unite == "GR":
                    unite_saisie_label = "g"
                    prix_reference_label = "/kg"
                elif stock_du_produit_pm.unite == "CL":
                    unite_saisie_label = "cl"
                    prix_reference_label = "/L"
                else:
                    unite_saisie_label = "g"
                    prix_reference_label = "/kg"
            except Exception:
                # Pas de stock (ne devrait pas arriver, save_related en crée un)
                # / No stock (should not happen, save_related creates one)
                unite_saisie_label = "g"
                prix_reference_label = "/kg"
            # Enrichir les tarifs poids_mesure avec l'unité de saisie + stock
            # / Enrich weight-based prices with input unit + stock
            for t in tarifs:
                if t.get("poids_mesure"):
                    t["unite_saisie_label"] = unite_saisie_label
                    t["prix_reference_label"] = prix_reference_label
                    t["stock_disponible"] = stock_disponible_pm
                    t["autoriser_hors_stock"] = autoriser_hors_stock_pm

        # Couleurs : override produit si défini, sinon catégorie
        # Colors: product override if set, otherwise category
        couleur_backgr = product.couleur_fond_pos or (
            categorie_pos.couleur_fond if categorie_pos else "#17a2b8"
        )
        couleur_texte_article = product.couleur_texte_pos or (
            categorie_pos.couleur_texte if categorie_pos else "#333333"
        )

        # Icône : override produit si défini, sinon icône de la catégorie, sinon rien
        # Icon: product override if set, otherwise category icon, otherwise nothing
        icone_brute = (
            product.icon_pos or (categorie_pos.icon if categorie_pos else None) or ""
        )

        # Nom d'icone Material Symbols, affiche tel quel par la caisse
        # / Material Symbols icon name, shown as-is by the POS
        icone_article = icone_brute
        icone_type = "ms" if icone_article else ""

        article_dict = {
            "id": str(product.uuid),
            "name": product.name,
            "prix": prix_en_centimes,
            "categorie": categorie_dict,
            # Contenance du tarif principal : stock retire par clic sur la tuile
            # (articles mono-tarif). Lue par la garde stock (articles.js).
            # / Main price contenance: stock removed per tile click. Read by the stock guard.
            "contenance": prix_obj.contenance or 1,
            # Unite du prix de la tuile : celle du premier tarif (les euros d'abord)
            # / Tile price unit: the first price's (euros first)
            "unite_label": _unite_du_tarif(prix_obj),
            "unite_courte": _initiales_de_la_monnaie(_unite_du_tarif(prix_obj)),
            "est_en_points": _tarif_est_en_points(prix_obj),
            "couleur_backgr": couleur_backgr,
            "couleur_texte": couleur_texte_article,
            "icone": icone_article,
            "icone_type": icone_type,  # "ms" | ""
            "bt_groupement": {
                # Groupement automatique par méthode de caisse — plus de champ groupe_pos
                # Automatic grouping by POS method — no more groupe_pos field
                "groupe": f"groupe_{product.methode_caisse or ('AD' if est_adhesion else 'VT')}",
            },
            "url_image": url_image,
            "est_adhesion": est_adhesion,
            "multi_tarif": multi_tarif,
            "a_prix_libre": a_prix_libre,
            "a_poids_mesure": a_poids_mesure,
            "unite_saisie_label": unite_saisie_label if a_poids_mesure else "",
            "prix_reference_label": prix_reference_label if a_poids_mesure else "",
            "tarifs": tarifs,
            "tarifs_json": dumps(tarifs) if tarifs else "[]",
            "methode_caisse": product.methode_caisse or "",
            # RC (cadeau) et TM (temps) : pas de symbole € sur le prix,
            # car ce ne sont pas des euros mais des unites de monnaie cadeau/temps.
            # / RC (gift) and TM (time): no € symbol on the price,
            # because they are not euros but gift/time currency units.
            "est_recharge_gratuite": product.methode_caisse
            in METHODES_RECHARGE_GRATUITES,
            # Mode édition : la tuile se glisse et ouvre le panneau article
            # seulement pour un article de vente. Sinon, elle est fixe et son
            # panneau renvoie à l'administration (cotton/articles.html).
            # / Edit mode: only sale articles are draggable and editable.
            "modifiable_en_caisse": l_article_se_modifie_depuis_la_caisse(product),
        }

        # --- Données stock pour l'affichage dans la tuile POS ---
        # Si le produit a un Stock suivi, on enrichit le dict avec l'état du stock.
        # Sinon (pas de Stock, ou Stock non suivi), stock_quantite=None
        # signifie "pas de gestion de stock".
        # / If the product has a tracked Stock, enrich the dict with stock state.
        # Otherwise, stock_quantite=None means "no stock management".
        stock_du_produit = stock_suivi_du_produit_ou_none(product)
        if stock_du_produit is not None:
            # Le stock disponible : le stock reel moins le stock reserve.
            # / Available stock: real stock minus reserved stock.
            etat_a_la_caisse = etat_du_stock_a_la_caisse(
                stock_du_produit, quantites_reservees
            )
            article_dict["stock_quantite"] = etat_a_la_caisse["quantite"]
            article_dict["stock_unite"] = stock_du_produit.unite
            article_dict["stock_en_alerte"] = etat_a_la_caisse["en_alerte"]
            article_dict["stock_en_rupture"] = etat_a_la_caisse["en_rupture"]
            article_dict["stock_bloquant"] = etat_a_la_caisse["bloquant"]
            article_dict["stock_autoriser_hors_stock"] = (
                stock_du_produit.autoriser_vente_hors_stock
            )
            article_dict["stock_afficher_en_caisse"] = (
                stock_du_produit.afficher_en_caisse
            )
            article_dict["stock_quantite_lisible"] = _formater_stock_lisible(
                etat_a_la_caisse["quantite"], stock_du_produit.unite
            )
        else:
            article_dict["stock_quantite"] = None

        articles.append(article_dict)

    # --- PV BILLETTERIE : construire les articles depuis les événements futurs ---
    # Chaque event → chaque Product lié → chaque Price publiée EUR = 1 tuile.
    # Jauge sur la tuile : Price.stock si défini, sinon Event.jauge_max.
    # Les articles du M2M (ci-dessus) sont déjà dans la liste.
    # / BILLETTERIE POS: build articles from future events.
    # Each event → each linked Product → each published EUR Price = 1 tile.
    # Gauge on tile: Price.stock if set, otherwise Event.jauge_max.
    # M2M articles (above) are already in the list.
    est_pv_billetterie = (
        point_de_vente_instance.comportement == PointDeVente.BILLETTERIE
    )
    if est_pv_billetterie and events_billetterie is not None:
        events_list, compteur_tickets_par_price = events_billetterie

        # Palette de couleurs pour distinguer les events visuellement
        # Chaque event reçoit une couleur de fond unique.
        # / Color palette to visually distinguish events.
        # Each event gets a unique background color.
        couleurs_events = [
            "#7C3AED",  # violet
            "#2563EB",  # bleu
            "#059669",  # vert emeraude
            "#D97706",  # ambre
            "#DC2626",  # rouge
            "#7C3AED",  # violet (cycle)
            "#0891B2",  # cyan
            "#BE185D",  # rose
        ]

        for index_event, event in enumerate(events_list):
            # Compteurs pré-calculés par annotation (0 requête)
            # / Pre-computed counters via annotation (0 queries)
            places_vendues_event = event.nb_tickets_valides
            jauge_max_event = event.jauge_max or 0
            est_complet_event = (
                jauge_max_event > 0
                and (places_vendues_event + event.nb_en_cours_achat) >= jauge_max_event
            )

            # Couleur de fond par event (palette cyclique)
            # / Background color per event (cyclic palette)
            couleur_fond_event = couleurs_events[index_event % len(couleurs_events)]

            # Produits publiés pré-chargés par Prefetch (to_attr, 0 requête)
            # / Published products pre-loaded by Prefetch (to_attr, 0 queries)
            produits_event = event.produits_publies
            if not produits_event:
                continue

            for product in produits_event:
                # Couleurs : couleur event par défaut, override par le produit si défini
                # / Colors: event color by default, product override if set
                categorie_pos = product.categorie_pos
                couleur_fond = product.couleur_fond_pos or couleur_fond_event
                couleur_texte = (
                    product.couleur_texte_pos
                    or (categorie_pos.couleur_texte if categorie_pos else None)
                    or "#ffffff"
                )
                # Icone Material (defaut : un billet) / Material icon (default: a ticket)
                icone_brute = (
                    product.icon_pos
                    or (categorie_pos.icon if categorie_pos else None)
                    or "confirmation_number"
                )
                icone_type = "ms"

                # Image du produit
                # / Product image
                url_image = None
                if product.img:
                    try:
                        url_image = product.img.med.url
                    except Exception:
                        url_image = None

                # Prix EUR pré-chargés par Prefetch (to_attr, 0 requête)
                # / EUR prices pre-loaded by Prefetch (to_attr, 0 queries)
                for price in product.prix_euros:
                    prix_en_centimes = int(round(price.prix * 100))

                    # Jauge : Price.stock si défini, sinon Event.jauge_max
                    # / Gauge: Price.stock if set, otherwise Event.jauge_max
                    if price.stock is not None and price.stock > 0:
                        # Jauge par tarif — lookup dans le dict batch (0 requête)
                        # / Per-rate gauge — lookup in batch dict (0 queries)
                        places_vendues_tuile = compteur_tickets_par_price.get(
                            (event.pk, price.pk), 0
                        )
                        jauge_max_tuile = price.stock
                        est_complet_tuile = places_vendues_tuile >= price.stock
                    else:
                        # Jauge globale de l'event
                        # / Global event gauge
                        jauge_max_tuile = jauge_max_event
                        places_vendues_tuile = places_vendues_event
                        est_complet_tuile = est_complet_event

                    pourcentage_tuile = (
                        int(round(places_vendues_tuile / jauge_max_tuile * 100))
                        if jauge_max_tuile
                        else 0
                    )

                    article_billet = {
                        # ID composite event__price : identifie sans ambiguïté
                        # quel tarif (Price) de quel événement (Event) le client a choisi.
                        # Le séparateur '__' ne conflicte pas avec '--' (multi-tarif).
                        # Le JS traite data-uuid comme une string opaque.
                        # / Composite event__price ID: unambiguously identifies
                        # which rate (Price) of which event (Event) the client chose.
                        "id": f"{event.uuid}__{price.uuid}",
                        "name": price.name or product.name,
                        "prix": prix_en_centimes,
                        # La catégorie utilise l'UUID de l'event pour le filtre sidebar
                        # / Category uses event UUID for sidebar filter
                        "categorie": {
                            "id": str(event.uuid),
                            "name": event.name,
                            "icon": "calendar_month",
                            "icone_type": "ms",
                            "couleur_backgr": couleur_fond,
                            "couleur_texte": couleur_texte,
                        },
                        "couleur_backgr": couleur_fond,
                        "couleur_texte": couleur_texte,
                        "icone": icone_brute,
                        "icone_type": icone_type,
                        "bt_groupement": {"groupe": "groupe_BI"},
                        "url_image": url_image,
                        "est_adhesion": False,
                        "multi_tarif": False,
                        "a_prix_libre": price.free_price,
                        "tarifs": [],
                        "tarifs_json": "[]",
                        "methode_caisse": "BI",
                        "event": {
                            "uuid": str(event.uuid),
                            "name": event.name,
                            "datetime": event.datetime,
                            "jauge_max": jauge_max_tuile,
                            "places_vendues": places_vendues_tuile,
                            "places_restantes": max(
                                0, jauge_max_tuile - places_vendues_tuile
                            )
                            if jauge_max_tuile
                            else None,
                            "pourcentage": pourcentage_tuile,
                            "complet": est_complet_tuile,
                        },
                    }
                    articles.append(article_billet)

    return articles


def _construire_donnees_categories(
    point_de_vente_instance, articles, events_billetterie=None
):
    """
    Construit les boutons de filtre a gauche de la caisse (« Tous » est dans le template).
    / Builds the filter buttons on the left of the POS ("All" is in the template).

    LOCALISATION : laboutik/views.py

    Les boutons viennent des categories des ARTICLES AFFICHES, deja construits par
    _construire_donnees_articles(). Une tuile masquee (recharge sans « mode
    recharge », produit sans tarif vendable...) ne cree donc pas de bouton vide.
    / Buttons come from the categories of the DISPLAYED articles, so a hidden tile
    never creates an empty button.

    Ordre des boutons :
    1. les categories des articles, triees par poid_liste puis nom ;
    2. « Adhésions » puis « Divers » : articles sans categorie, s'il y en a ;
    3. PV BILLETTERIE : les evenements a venir, avec date et mini-jauge.
    Le filtre se fait cote navigateur sur la classe CSS cat-<id> de chaque tuile
    (laboutik/static/js/articles.js).
    / Order: real categories, then fallback buttons, then events.

    :param point_de_vente_instance: le PointDeVente affiche
    :param articles: la liste rendue par _construire_donnees_articles()
    :param events_billetterie: le resultat de _charger_events_billetterie(), ou None
    :return: list de dicts {id, name, icon, icone_type, ...}
    """
    # --- 1. Lire les categories des articles affiches ---
    # / Read the categories of the displayed articles
    identifiants_des_categories_des_articles = set()
    il_y_a_des_adhesions_sans_categorie = False
    il_y_a_des_articles_sans_categorie = False
    # Une tuile billet porte l'uuid de son evenement comme categorie. Aucune
    # CategorieProduct n'a cet uuid : la requete plus bas l'ignore. Le bouton de
    # l'evenement est ajoute a l'etape 3.
    # / A ticket tile carries its event uuid as category: the query ignores it.
    for article in articles:
        identifiant_de_la_categorie = article["categorie"]["id"]
        if identifiant_de_la_categorie == CATEGORIE_ADHESIONS_PAR_DEFAUT["id"]:
            il_y_a_des_adhesions_sans_categorie = True
        elif identifiant_de_la_categorie == CATEGORIE_PAR_DEFAUT["id"]:
            il_y_a_des_articles_sans_categorie = True
        else:
            identifiants_des_categories_des_articles.add(identifiant_de_la_categorie)

    # Une seule requete, pour avoir l'ordre choisi dans l'admin (poid_liste).
    # / One query, to get the admin-chosen order (poid_liste).
    categories_qs = CategorieProduct.objects.filter(
        uuid__in=identifiants_des_categories_des_articles
    ).order_by("poid_liste", "name")
    categories = []
    for categorie in categories_qs:
        # Icone Material (defaut : grille) / Material icon (default: grid)
        icone_cat = categorie.icon or "apps"
        icone_type_cat = "ms"
        categories.append(
            {
                "id": str(categorie.uuid),
                "name": categorie.name,
                "icon": icone_cat,
                "icone_type": icone_type_cat,
                # Couleur du liseré dans le menu (cotton/categories.html).
                # Vide = liseré vert par défaut.
                # / Sidebar stripe color. Empty = default green stripe.
                "couleur_fond": categorie.couleur_fond,
                # Une vraie CategorieProduct : elle se glisse en mode édition
                # (classe category-item-deplacable, mode_edition.js). Les boutons de
                # repli et les évènements n'ont pas cette clé : ils restent en place.
                # / A real category: draggable in edit mode. Fallbacks and events are not.
                "deplacable": True,
            }
        )

    # --- 2. Les boutons de repli, pour les articles sans categorie ---
    # / Fallback buttons, for articles without a category
    if il_y_a_des_adhesions_sans_categorie:
        categories.append(CATEGORIE_ADHESIONS_PAR_DEFAUT)
    if il_y_a_des_articles_sans_categorie:
        categories.append(CATEGORIE_PAR_DEFAUT)

    # --- 3. PV BILLETTERIE : les evenements a venir, comme pseudo-categories ---
    # La jauge event dans la sidebar = jauge globale (toutes catégories confondues)
    # / BILLETTERIE POS: add future events as pseudo-categories
    # Event gauge in sidebar = global gauge (all rates combined)
    est_pv_billetterie = (
        point_de_vente_instance.comportement == PointDeVente.BILLETTERIE
    )
    if est_pv_billetterie and events_billetterie is not None:
        events_list, _compteur = events_billetterie

        for event in events_list:
            # Ignorer les events sans produit publié (déjà filtré par Prefetch)
            # / Skip events without published products (already filtered by Prefetch)
            if not event.produits_publies:
                continue

            places_vendues = event.nb_tickets_valides
            jauge_max = event.jauge_max or 0
            pourcentage = (
                int(round(places_vendues / jauge_max * 100)) if jauge_max else 0
            )
            est_complet = (
                jauge_max > 0
                and (places_vendues + event.nb_en_cours_achat) >= jauge_max
            )
            categories.append(
                {
                    "id": str(event.uuid),
                    "name": event.name,
                    "icon": "calendar_month",
                    "icone_type": "ms",
                    "is_event": True,
                    "date": event.datetime,
                    "jauge_max": jauge_max,
                    "places_vendues": places_vendues,
                    "pourcentage": pourcentage,
                    "complet": est_complet,
                }
            )

    return categories


def _trouver_le_responsable_de_la_carte(tag_id):
    """
    Cherche le responsable de caisse à partir d'un tag NFC.
    / Looks up the cash register manager from an NFC tag.

    LOCALISATION : laboutik/views.py

    La carte primaire n'est pas un objet en base : c'est la carte du compte d'un
    responsable. On remonte donc tag -> carte -> compte -> responsable.
    / The primary card is not stored: tag -> card -> account -> manager.

    Lecture locale pure : appelée hors de tout bloc atomic par carte_primaire(),
    après le rapatriement éventuel de la carte.
    / Pure local read.

    :param tag_id: tag NFC lu par le lecteur (str)
    :return: (responsable, carte, erreur_str). erreur_str vaut None si trouvé.
    """
    try:
        carte_cashless = CarteCashless.objects.get(tag_id=tag_id)
    except CarteCashless.DoesNotExist:
        return None, None, _("Carte inconnue")

    responsable = responsable_de_la_carte(carte_cashless)
    if responsable is None:
        # Une ancienne carte primaire sans compte n'a pas été reprise en
        # responsable par la migration 0006. On le dit à la caisse, pour que
        # le lieu crée le responsable dans l'administration.
        # / An old primary card without account was not turned into a manager.
        # TODO : retirer ce test avec la table CartePrimaire (DeleteModel).
        # / TODO: remove this check with the CartePrimaire table.
        carte_etait_une_ancienne_carte_primaire = CartePrimaire.objects.filter(
            carte=carte_cashless
        ).exists()
        if carte_etait_une_ancienne_carte_primaire:
            return None, carte_cashless, _(
                "Carte primaire mais non liée à un responsable. "
                "Merci de créer un responsable dans l'administration."
            )
        return None, carte_cashless, _("Carte non primaire")

    return responsable, carte_cashless, None


def _verifier_carte_primaire_aupres_de_l_ancien_fedow(carte_primaire):
    """
    Demande à l'ancien Fedow si la carte est encore une carte primaire de ce lieu.
    Retourne None si oui, sinon le message d'erreur à afficher.
    / Asks the old Fedow whether the card is still a primary card of this venue.
    Returns None if so, otherwise the error message to display.

    LOCALISATION : laboutik/views.py

    Appelée par CaisseViewSet.carte_primaire(), à l'ouverture de la caisse par
    badge, et par la tireuse (controlvanne/billing.py). L'ancien Fedow fait
    autorité : il peut retirer une carte primaire sans prévenir la caisse (VOID de
    la carte, carte perdue). Il calcule `is_primary` pour le lieu qui signe la
    requête.

    FLUX :
    1. Lieu non relié à l'ancien Fedow : refus.
    2. On lit la carte sur l'ancien Fedow (`NFCcard.retrieve`). Serveur injoignable,
       erreur HTTP, réponse illisible ou carte inconnue : refus.
    3. `is_primary` faux : refus. Rien n'est supprimé en local : la carte primaire
       n'est pas un objet en base. Un admin la redéclare en enregistrant à nouveau
       le responsable (Administration/admin/laboutik.py).
    4. `is_primary` vrai : None.
    / Unlinked venue, read error or is_primary false: refused, nothing deleted.

    :param carte_primaire: CarteCashless du responsable
    :return: None si la carte est confirmée, sinon le message d'erreur (str)
    """
    tag_id_de_la_carte = carte_primaire.tag_id

    # Garde indispensable : on teste can_fedow() AVANT de créer FedowAPI. Sur un lieu
    # sans place Fedow, sa création lancerait create_place() (un appel réseau).
    # / Mandatory guard: check can_fedow() BEFORE building FedowAPI.
    lieu_relie_a_l_ancien_fedow = FedowConfig.get_solo().can_fedow()
    if not lieu_relie_a_l_ancien_fedow:
        logger.error(
            f"carte_primaire : ouverture refusée pour la carte {carte_courte(tag_id_de_la_carte)}, "
            f"le lieu n'est pas relié à l'ancien Fedow."
        )
        return _("Ce lieu n'est pas relié à Fedow : prévenez un responsable.")

    # Toute erreur de lecture refuse l'ouverture : on ne sait pas si la carte est
    # encore primaire. Le message est le même pour toutes les causes, la cause
    # réelle part dans le journal.
    # / Any read error refuses the opening.
    message_verification_impossible = _(
        "Impossible de vérifier la carte primaire auprès de Fedow. "
        "Réessayez dans un instant, puis prévenez un responsable si cela recommence."
    )
    try:
        fiche_de_la_carte = FedowAPI().NFCcard.retrieve(tag_id_de_la_carte)
    # Branche séparée pour un journal plus clair : le gérant lit « carte inconnue ».
    # / Separate branch for a clearer log: the manager reads "unknown card".
    except CarteInconnueDeFedow as erreur_carte_inconnue:
        logger.error(
            f"carte_primaire : ouverture refusée, carte {carte_courte(tag_id_de_la_carte)} "
            f"inconnue de l'ancien Fedow : {erreur_carte_inconnue}"
        )
        return message_verification_impossible
    except Exception as erreur_de_l_ancien_fedow:
        logger.error(
            f"carte_primaire : ouverture refusée, lecture de la carte "
            f"{carte_courte(tag_id_de_la_carte)} sur l'ancien Fedow en échec : "
            f"{type(erreur_de_l_ancien_fedow).__name__} {erreur_de_l_ancien_fedow}"
        )
        return message_verification_impossible

    carte_encore_primaire = fiche_de_la_carte["is_primary"]
    if not carte_encore_primaire:
        logger.warning(
            f"carte_primaire : la carte {carte_courte(tag_id_de_la_carte)} n'est pas "
            f"déclarée primaire pour ce lieu sur l'ancien Fedow."
        )
        return _(
            "Cette carte n'est pas déclarée comme carte primaire auprès de Fedow. "
            "Un admin doit enregistrer à nouveau ce responsable de caisse."
        )

    return None


def _le_responsable_peut_recharger(request):
    """
    Le responsable de la caisse a-t-il le droit de recharger une carte cashless ?
    / May the register's manager top up a cashless card?

    LOCALISATION : laboutik/views.py

    Règle métier : le droit vient de la case « Mode recharge » du responsable de
    caisse (ResponsableCaisse.mode_recharge), lue EN BASE via la session. Un point
    de vente Cashless ne donne pas ce droit.
    Sans le droit : pas de zone « Recharger » au check carte, pas de tuile de
    recharge sur la grille, et le serveur refuse toute recharge.
    Un responsable en mode recharge n'ouvre la caisse que par sa carte primaire
    (laboutik.models.responsables_choisissables_dans_la_liste).
    / The right comes from the manager's "top-up mode" box, read from the database
    through the session. Such a manager opens the register only with the card.

    Utilise par / Used by : PaiementViewSet.retour_carte(),
    PaiementViewSet.recharge_carte(), _extraire_articles_du_panier(),
    CaisseViewSet.point_de_vente()

    :return: bool
    """
    responsable = responsable_de_la_session(request)
    return responsable.mode_recharge


def _responsable_en_mode_gerant(request):
    """
    Le responsable de la caisse est-il en mode gérant ?
    / Is the register's manager in manager mode?

    LOCALISATION : laboutik/views.py

    Le droit vient de la case « Mode gérant » du responsable de caisse
    (ResponsableCaisse.edit_mode), lue EN BASE via la session.
    Il ouvre le mode édition, le panneau article et tous ses écrans : Stock,
    Catégorie, Points de vente, Tarifs, Apparence.
    / The right comes from ResponsableCaisse.edit_mode, read from the database.
    / It opens edit mode, the article panel and all its screens.

    Utilise par / Used by : ArticlePanelViewSet._verifier_mode_gerant()

    :return: bool
    """
    responsable = responsable_de_la_session(request)
    return responsable.edit_mode


def _carte_qui_signe(request):
    """
    La carte primaire qui signe les opérations sur l'ancien Fedow, ou None.
    / The primary card that signs operations on the old Fedow, or None.

    LOCALISATION : laboutik/views.py

    L'ancien Fedow exige une carte primaire du lieu pour débiter du FED
    (`_debiter_legacy`) ou vider une carte (`_vider_la_carte_sur_l_ancien_fedow`).
    Dans l'ordre :
    1. la carte du responsable de la session (c'est la carte badgée, quand on a
       ouvert par badge : une carte par compte) ;
    2. sinon la carte primaire la plus ancienne du lieu (même règle que la tireuse).
    / The session manager's card, else the venue's oldest.

    :return: CarteCashless ou None
    """
    responsable = responsable_de_la_session(request)
    carte_du_responsable = responsable.carte_primaire()
    if carte_du_responsable is not None:
        return carte_du_responsable

    return carte_primaire_la_plus_ancienne_du_lieu()


def _tag_de_la_carte_qui_signe(request):
    """
    Le tag de `_carte_qui_signe`, ou "" s'il n'y en a pas : `_debiter_legacy`
    refuse alors l'opération.
    / The tag of _carte_qui_signe, or "" (then _debiter_legacy refuses).
    """
    carte = _carte_qui_signe(request)
    if carte is None:
        return ""
    return carte.tag_id


def _declarer_la_carte_du_responsable_sans_bloquer(responsable):
    """
    Déclare la carte du responsable à l'ancien Fedow, sans bloquer l'ouverture.
    / Declares the manager's card to the old Fedow, without blocking the opening.

    LOCALISATION : laboutik/views.py

    Appelée à l'ouverture PAR LA LISTE. La carte d'un responsable peut avoir été
    liée APRÈS la création du responsable (ou remplacée après une perte) : elle
    n'est alors pas déclarée primaire chez l'ancien Fedow, qui refuserait les
    débits FED et les vidages qu'elle signe. La déclaration est idempotente
    (réponse 208 si déjà faite).
    Une erreur ne bloque pas : on ouvre par la liste sans avoir besoin de Fedow.
    Elle part dans le journal.
    Le badge, lui, ne déclare rien : une carte posée que Fedow ne confirme pas
    (carte perdue, VOID) doit être refusée.
    / Called on opening BY THE LIST. Idempotent. Never blocks. The badge path never
      declares: an unconfirmed tapped card must be refused.

    :param responsable: ResponsableCaisse
    """
    carte_du_responsable = responsable.carte_primaire()
    if carte_du_responsable is None:
        return
    try:
        declarer_la_carte_primaire_a_l_ancien_fedow(carte_du_responsable)
    except Exception as erreur_de_l_ancien_fedow:
        logger.error(
            f"Ouverture par la liste : carte {carte_courte(carte_du_responsable.number)} "
            f"du responsable {uuid_court(responsable.uuid)} non déclarée à l'ancien Fedow : "
            f"{type(erreur_de_l_ancien_fedow).__name__} {erreur_de_l_ancien_fedow}"
        )


def obtenir_wallet_carte_depuis_fedow(carte):
    """
    Demande a Fedow (source de verite) le wallet de la carte et le miroir en
    local avec le MEME uuid. C'est le seul moyen d'avoir un wallet capable de
    recevoir du FED (qui vit dans Fedow), exactement comme le fait LaBoutik V1.
    / Asks Fedow (source of truth) for the card's wallet and mirrors it locally
    with the SAME uuid — the only way to hold FED (which lives in Fedow).

    LOCALISATION : laboutik/views.py

    POINT DE DEBRANCHEMENT : le jour ou le Fedow legacy sera debranche, on
    remplacera UNIQUEMENT le corps de cette fonction par une creation interne
    (fedow_core), sans toucher au reste du POS.
    / DEBRANCH POINT: when legacy Fedow is removed, replace ONLY this body with
    an internal (fedow_core) wallet creation.

    Retourne le Wallet (uuid Fedow) ou None si Fedow ne connait pas la carte.
    La carte locale existe déjà : les points de scan la rapatrient depuis l'ancien
    Fedow si besoin (QrcodeCashless/services.py, trouver_ou_rapatrier_la_carte).
    / Returns the Wallet (Fedow uuid) or None if Fedow doesn't know the card.

    EFFET DE BORD : si Fedow signale une carte anonyme (wallet ephemere) et que la
    carte locale n'a pas encore d'user, la fonction RATTACHE le wallet a la carte
    (carte.save(update_fields=["wallet_ephemere"])). Sinon, aucune ecriture.
    / SIDE EFFECT: for an anonymous card (ephemeral wallet) with no user yet, attaches
    the wallet to the local card via carte.save(). Otherwise no write.

    :param carte: CarteCashless
    :return: Wallet | None
    """
    # Garde indispensable : on teste can_fedow() AVANT d'instancier FedowAPI.
    # Sinon, sur un tenant sans place Fedow configurée, l'instanciation de
    # PlaceFedow déclenche create_place() (handshake réseau involontaire) à
    # chaque scan. Sans Fedow, le wallet ne peut pas être résolu : on retourne
    # None et l'appelant lèvera son exception "carte inconnue de Fedow".
    # / Mandatory guard: check can_fedow() BEFORE instantiating FedowAPI. Otherwise,
    # on a tenant with no Fedow place, instantiating PlaceFedow triggers create_place()
    # (an unwanted network handshake) on every scan. Without Fedow the wallet cannot be
    # resolved: return None and let the caller raise its "card unknown to Fedow" error.
    if not FedowConfig.get_solo().can_fedow():
        return None

    # On demande a Fedow le wallet de la carte (par son tag_id physique).
    # / Ask Fedow for the card's wallet (by its physical tag_id).
    serialized = FedowAPI().NFCcard.card_tag_id_retrieve(carte.tag_id)
    if serialized is None:
        # Fedow ne connait pas la carte (404) ou est indisponible : on ne cree
        # PAS de wallet local, sinon on creerait un doublon deconnecte de Fedow.
        # / Fedow doesn't know the card / is down: do NOT create a local wallet.
        logger.warning(
            f"obtenir_wallet_carte_depuis_fedow : carte {carte_courte(carte.tag_id)} inconnue de Fedow"
        )
        return None

    # Miroir local du wallet Fedow, avec le MEME uuid (Fedow fait foi).
    # / Local mirror of the Fedow wallet, with the SAME uuid (Fedow is the source).
    wallet, _cree = Wallet.objects.get_or_create(
        uuid=serialized["wallet_uuid"],
        defaults={
            "origin": connection.tenant,
            # Le numero imprime, jamais le tag NFC : ce nom s'affiche dans l'admin.
            # / Printed number, never the NFC tag: this name shows in the admin.
            "name": f"Wallet carte {carte.number}",
        },
    )

    # Carte anonyme cote Fedow (wallet ephemere, pas encore d'user) : on rattache
    # ce wallet a la carte locale pour les prochains scans.
    # / Anonymous card on Fedow side: attach this wallet to the local card.
    if serialized["is_wallet_ephemere"] and not carte.user:
        carte.wallet_ephemere = wallet
        carte.save(update_fields=["wallet_ephemere"])

    return wallet


def _obtenir_ou_creer_wallet(carte):
    """
    Retourne le wallet associé à une CarteCashless.
    Returns the wallet associated with a CarteCashless.

    LOCALISATION : laboutik/views.py

    Priorité / Priority :
    1. carte.user.wallet (si user et wallet existent)
    2. carte.wallet_ephemere (si existe)
    3. Créer un wallet éphémère et l'attacher à la carte

    :param carte: CarteCashless
    :return: Wallet
    """
    # 1. Carte liée à un user qui a déjà un wallet
    # 1. Card linked to a user who already has a wallet
    if carte.user and carte.user.wallet:
        return carte.user.wallet

    # 2. Carte anonyme avec wallet éphémère existant
    # 2. Anonymous card with existing ephemeral wallet
    if carte.wallet_ephemere:
        return carte.wallet_ephemere

    # 3. Pas de wallet local connu → on demande a Fedow (source de verite) le
    # wallet de la carte et on le miroir (meme uuid). Obligatoire pour pouvoir
    # recevoir du FED. On ne fabrique PLUS de wallet local a uuid aleatoire :
    # sinon doublon deconnecte de Fedow, impossible d'y charger du FED.
    # / No known local wallet → ask Fedow (source of truth) and mirror its uuid.
    wallet = obtenir_wallet_carte_depuis_fedow(carte)
    if wallet is None:
        raise Exception(
            f"Carte {carte_courte(carte.tag_id)} inconnue de Fedow (ou Fedow indisponible). "
            f"Elle doit etre provisionnee dans Fedow avant usage."
        )
    return wallet


def _jeton_fed_de_la_fiche(fiche_de_la_carte):
    """
    Le jeton FED du portefeuille d'une carte, dans sa fiche de l'ancien Fedow, ou None.
    / The FED token of a card's wallet, in its old Fedow record, or None.

    LOCALISATION : laboutik/views.py

    SEUL LE FED SE DÉPENSE ICI. Un lieu V2 n'a ni monnaie locale propre ni fédération
    avec la monnaie locale d'un autre lieu sur l'ancien Fedow : la bascule vers V2 l'exige
    (`Customers/bascule_vers_v2.py`, raisons 3 et 5). Les autres jetons de la fiche
    (monnaie d'un autre lieu, adhésions…) ne sont donc jamais comptés ni débités.
    / ONLY FED IS SPENT HERE: a V2 venue has no own or federated legacy local currency.

    :param fiche_de_la_carte: dict rendu par `NFCcard.retrieve` (CardValidator)
    :return: dict du jeton (TokenValidator) ou None
    """
    for jeton in fiche_de_la_carte["wallet"]["tokens"]:
        if jeton["asset_category"] == "FED":
            return jeton
    return None


# Une vente attend cette lecture. Le délai vaut pour la connexion, puis pour la réponse.
# Gunicorn tue un worker après 30 s, et un paiement fait jusqu'à trois lectures : une par
# carte, plus une après le rattachement d'une adhésion.
# / A sale waits for this read: 10 s to connect, then 10 s for the reply. Gunicorn kills
# a worker after 30 s, and a payment makes up to three reads.
DELAI_DE_LECTURE_DU_FED_EN_SECONDES = 10


def lire_depensable_fed_frais(carte):
    """
    Lit le FED dépensable d'une carte EN TEMPS RÉEL sur l'ancien Fedow, par sa fiche.
    / Reads a card's spendable FED in real time on the old Fedow, through its record.

    LOCALISATION : laboutik/views.py

    LA LECTURE PART DE LA CARTE, JAMAIS DE LA PERSONNE. L'ancien Fedow rend le portefeuille
    de la carte (`GET card/{tag_id}/`) : celui de la personne si la carte est liée, le
    portefeuille éphémère sinon (carte rechargée à une borne avec TPE, par exemple). Le
    `user` de la copie locale de la carte ne compte donc pas : il peut manquer.
    / The read starts from the CARD, never from the person: the old Fedow returns the
    person's wallet for a linked card, the ephemeral wallet otherwise.

    Ce solde sert à l'affichage (obtenir_solde_complet_carte) et à la cascade de paiement
    (caisse, tireuse). Il est toujours lu frais : il peut être débité juste après.
    Dégradé en silence si l'ancien Fedow ne répond pas : la vente n'est jamais bloquée.
    / Used by the display and the payment cascade. Always fresh. Degraded silently.

    :param carte: CarteCashless
    :return: tuple (fed_centimes: int, fed_disponible: bool)
        fed_disponible=False si le lieu n'est pas relié à l'ancien Fedow, ou s'il ne
        répond pas. Une carte inconnue de l'ancien Fedow vaut (0, True) : il a répondu,
        et cette carte n'y a rien.
    """
    try:
        fedow_config = FedowConfig.get_solo()
        # On teste can_fedow() AVANT d'instancier FedowAPI : sinon, sur un tenant sans place,
        # l'instanciation déclencherait une création de place (effet de bord).
        # / Check can_fedow() BEFORE instantiating FedowAPI (avoids a place creation side effect).
        if not fedow_config.can_fedow():
            return 0, False
        fedow_api = FedowAPI(fedow_config=fedow_config)
        fiche_de_la_carte = fedow_api.NFCcard.retrieve(
            carte.tag_id, timeout=DELAI_DE_LECTURE_DU_FED_EN_SECONDES
        )
    except CarteInconnueDeFedow:
        return 0, True
    except Exception as erreur_fedow:
        # Fedow injoignable ou lent : on dégrade en silence.
        # / Fedow unreachable or slow: degrade silently.
        logger.warning(f"lire_depensable_fed_frais : solde FED indisponible — {erreur_fedow}")
        return 0, False

    jeton_fed = _jeton_fed_de_la_fiche(fiche_de_la_carte)
    if jeton_fed is None:
        return 0, True
    return int(jeton_fed["value"]), True


def obtenir_solde_complet_carte(carte):
    """
    Lit le solde complet d'une carte : monnaies locales (fedow_core) + solde FED du réseau (Fedow).
    / Reads a card's full balance: local currencies (fedow_core) + FED network balance (Fedow).

    LOCALISATION : laboutik/views.py

    POURQUOI : au POS V2, une carte peut porter deux sortes de monnaie :
    - les monnaies locales du lieu, stockées dans la base locale (fedow_core) ;
    - le solde FED du réseau fédéré, stocké sur le serveur Fedow distant.
    On veut afficher (et plus tard débiter) les DEUX, donc on lit les deux sources.

    Le solde FED est lu EN TEMPS RÉEL (sans cache) car il peut servir tout de suite à un
    paiement. Si le Fedow ne répond pas, on dégrade en silence : on garde les soldes locaux
    et on signale le réseau comme indisponible (jamais de blocage de la vente).

    / At a V2 POS, a card may carry two kinds of money: local currencies (fedow_core, local DB)
    / and the FED network balance (remote Fedow). We read both. The FED balance is read in real
    / time (no cache) as it may be spent right away; degraded silently if Fedow is unreachable.

    LE TOTAL EN EUROS SUIT LA CASCADE DE PAIEMENT : `locaux_centimes` ne compte que ce
    que la caisse peut dépenser ici (_soldes_de_la_cascade_fiduciaire : cadeau, local,
    fédéré, monnaies accessibles au lieu). Le temps, la fidélité et la monnaie locale
    d'un lieu hors fédération restent dans `tokens_locaux` (affichés à part, sous leur
    nom), jamais dans le total en euros.
    / THE EURO TOTAL FOLLOWS THE PAYMENT CASCADE: only what the register can spend here.
    / Time, loyalty and non-federated local currencies stay in tokens_locaux only.

    :param carte: CarteCashless
    :return: dict avec / dict with
        - tokens_locaux : liste de dicts (asset_name, asset_category, value_euros, provenance),
          TOUS les jetons non nuls du wallet / ALL non-zero tokens of the wallet
        - locaux_centimes : total dépensable ici en euros, hors FED réseau (int, centimes)
        - fed_centimes : solde FED dépensable (int, centimes), 0 si indisponible
        - fed_disponible : bool, False si pas de place Fedow / Fedow injoignable
        - total_centimes : locaux_centimes + fed_centimes (int, centimes)
    """
    # Wallet local de la carte (crée un éphémère si la carte est anonyme).
    # / Card's local wallet (creates an ephemeral one if the card is anonymous).
    wallet = _obtenir_ou_creer_wallet(carte)

    # 1. Monnaies locales : on liste tous les tokens du wallet (base locale fedow_core),
    #    pour l'affichage détaillé.
    # 1. Local currencies: list all wallet tokens (local fedow_core DB), for display.
    tokens_locaux = []
    for token in WalletService.obtenir_tous_les_soldes(wallet):
        # Ignore token with 0 value
        if token.value == 0:
            continue

        tokens_locaux.append(
            {
                "asset_name": token.asset.name,
                "asset_category": token.asset.category,
                # Affichage uniquement (formate par floatformat cote template) : le
                # total reellement depensable reste calcule en centimes entiers
                # (locaux_centimes ci-dessous), jamais a partir de ce float.
                # / Display only (floatformat in template); the spendable total stays
                # in integer cents (locaux_centimes), never derived from this float.
                "value_euros": token.value / 100,
                "provenance": token.asset.tenant_origin.name,
            }
        )

    # Le total en euros : ce que la cascade de paiement dépenserait ici, ni plus ni moins.
    # / The euro total: what the payment cascade would spend here, no more, no less.
    assets_accessibles = AssetService.obtenir_assets_accessibles(connection.tenant)
    soldes_de_la_cascade = _soldes_de_la_cascade_fiduciaire(wallet, assets_accessibles)
    locaux_centimes = 0
    for solde_en_centimes in soldes_de_la_cascade.values():
        locaux_centimes += solde_en_centimes

    # 2. Solde FED du réseau, lu par la carte : liée ou anonyme, elle a peut-être du FED.
    #    Délégué à lire_depensable_fed_frais (lecture fraîche, dégradée si Fedow injoignable).
    # 2. FED network balance, read through the card, linked or anonymous. Delegated to
    #    lire_depensable_fed_frais (fresh read, degraded if Fedow is unreachable).
    fed_centimes, fed_disponible = lire_depensable_fed_frais(carte)

    return {
        "tokens_locaux": tokens_locaux,
        "locaux_centimes": locaux_centimes,
        "fed_centimes": fed_centimes,
        "fed_disponible": fed_disponible,
        "total_centimes": locaux_centimes + fed_centimes,
    }


def _soldes_locaux_pour_affichage(wallet):
    """
    Liste les soldes locaux d'un wallet, prets pour l'affichage en pastilles.
    / Lists a wallet's local balances, ready for pill display.

    LOCALISATION : laboutik/views.py

    Lecture locale seulement (fedow_core), sans appel au Fedow distant :
    l'ecran « fonds insuffisants » doit s'afficher tout de suite.
    / Local read only, no remote Fedow call: the screen must show at once.

    Utilise par / Used by : _payer_par_nfc() → hx_funds_insufficient.html

    :param wallet: Wallet de la carte
    :return: liste de dicts {asset_name, asset_category, value_euros}
    """
    soldes_pour_affichage = []
    for token in WalletService.obtenir_tous_les_soldes(wallet):
        soldes_pour_affichage.append(
            {
                "asset_name": token.asset.name,
                "asset_category": token.asset.category,
                "value_euros": token.value / 100,
            }
        )
    return soldes_pour_affichage


def _repartir_legacy_sur_articles(lignes_complement, transactions_legacy):
    """
    Répartit les transactions du débit legacy (renvoyées par Fedow) sur les parts d'articles
    NON couvertes par les monnaies locales, en gardant chaque asset / moyen de paiement DISTINCT.
    / Distributes the legacy debit transactions (returned by Fedow) over the article parts NOT
    covered by local currencies, keeping each asset / payment method DISTINCT.

    LOCALISATION : laboutik/views.py

    Le débit legacy de la caisse V2 rend UNE transaction, en FED (`STRIPE_FED`, monnaie gérée
    par la COOPÉRATIVE) : `_debiter_legacy`. La fonction accepte pourtant une liste de
    transactions et garde chaque moyen DISTINCT : une LigneArticle par (article, asset legacy),
    avec le BON moyen de paiement, pour que la compta attribue chaque euro au bon responsable.
    / The V2 register's legacy debit returns ONE FED transaction; the function still accepts a
    list and keeps each payment method distinct.

    :param lignes_complement: liste de tuples (article_dict, None, montant_centimes, None)
        — les parts d'articles non couvertes par les locaux (asset=None), dans l'ordre.
    :param transactions_legacy: liste de tuples (asset_uuid, montant_centimes, payment_method,
        uuid_de_la_transaction) rendus par `_debiter_legacy` — ce que Fedow a réellement débité
        (1 par asset legacy), moyen déjà résolu, dans l'ordre. Seuls les trois premiers
        éléments servent ici : l'uuid de la transaction sert aux RÈGLEMENTS, que l'appelant
        écrit directement depuis `transactions_legacy` (une part d'article perd le lien avec
        sa transaction).
        INVARIANT : somme des montants legacy == somme des montants de lignes_complement.
    :return: liste de tuples (article_dict, asset_uuid, montant_centimes, payment_method)
        — 1 par recouvrement (article × transaction), prête pour _creer_lignes_articles_cascade.
    """
    lignes_legacy = []

    # File des transactions à consommer, dans l'ordre renvoyé par Fedow (mutable : on décrémente).
    # On lit les trois premiers éléments par leur position : un éventuel élément de plus
    # (l'uuid de la transaction) est ignoré ici.
    # / Queue of transactions to consume, in Fedow's order (mutable: we decrement amounts).
    #   The first three elements are read by position: an extra element (the uuid) is ignored.
    file_transactions = []
    for transaction_legacy in transactions_legacy:
        asset_uuid = transaction_legacy[0]
        montant = transaction_legacy[1]
        payment_method = transaction_legacy[2]
        file_transactions.append([asset_uuid, montant, payment_method])
    index_transaction = 0

    # Pour chaque part d'article à couvrir, on pioche dans les transactions tant qu'il reste
    # un montant à couvrir. Une part peut être couverte par plusieurs transactions (donc
    # plusieurs LigneArticle), et une transaction peut couvrir plusieurs articles.
    # / For each article part, draw from transactions until covered. A part may span several
    # transactions (several LigneArticle); a transaction may cover several articles.
    for (article, _asset_none, montant_article, _pm_none) in lignes_complement:
        reste_a_couvrir = montant_article
        while reste_a_couvrir > 0:
            asset_uuid, montant_transaction, payment_method = file_transactions[index_transaction]
            couvert = min(reste_a_couvrir, montant_transaction)
            lignes_legacy.append((article, asset_uuid, couvert, payment_method))
            reste_a_couvrir -= couvert
            file_transactions[index_transaction][1] -= couvert
            # Transaction épuisée → on passe à la suivante.
            # / Transaction exhausted → move to the next one.
            if file_transactions[index_transaction][1] == 0:
                index_transaction += 1

    return lignes_legacy


def _decouper_lignes_complement(lignes_complement, montant_a_couvrir):
    """
    Découpe les lignes complément (asset=None) en deux : la part couverte par `montant_a_couvrir`
    (ex: le FED disponible) et le reste (qui ira en espèces/CB).
    / Splits the complement lines (asset=None) in two: the part covered by `montant_a_couvrir`
    (e.g. the available FED) and the rest (which will be paid by cash/CC).

    LOCALISATION : laboutik/views.py

    Sert au paiement COMPLÉMENTAIRE : quand la carte a un peu de FED mais pas assez, le FED couvre
    `montant_a_couvrir` centimes des articles non couverts par les locaux, et le solde restant est
    réglé par le moyen complémentaire (espèces, CB).
    / Used for the COMPLEMENT payment: FED covers `montant_a_couvrir`, the rest by cash/CC.

    :param lignes_complement: liste de tuples (article_dict, None, montant_centimes, None)
    :param montant_a_couvrir: int — centimes que le FED va couvrir (≤ somme des lignes_complement)
    :return: tuple (lignes_couvertes, lignes_reste), même format de tuples, l'une comme l'autre.
        lignes_couvertes : la part FED (somme == montant_a_couvrir).
        lignes_reste : la part restante (espèces/CB).
    """
    lignes_couvertes = []
    lignes_reste = []
    restant_a_couvrir = montant_a_couvrir
    for (article, _none, montant, _pm) in lignes_complement:
        if restant_a_couvrir >= montant:
            # Toute la part de cet article est couverte par le FED.
            # / This whole article part is covered by FED.
            lignes_couvertes.append((article, None, montant, None))
            restant_a_couvrir -= montant
        elif restant_a_couvrir > 0:
            # Cet article est coupé en deux : une part FED, une part complément.
            # / This article is split: a FED part and a complement part.
            lignes_couvertes.append((article, None, restant_a_couvrir, None))
            lignes_reste.append((article, None, montant - restant_a_couvrir, None))
            restant_a_couvrir = 0
        else:
            # Plus de FED disponible : tout en complément.
            # / No FED left: everything goes to complement.
            lignes_reste.append((article, None, montant, None))
    return lignes_couvertes, lignes_reste


def _calculer_soldes_apres_paiement(wallet, lignes_debitees):
    """
    Construit l'avant / apres de la carte pour l'ecran de succes.
    / Builds the card's before / after for the success screen.

    LOCALISATION : laboutik/views.py

    Pour chaque monnaie (Asset local) debitee pendant la vente, on donne :
    - ce qui a ete paye avec cette monnaie ;
    - le solde apres la vente (lu dans le wallet) ;
    - le solde avant le paiement = solde apres + montant paye.

    Le solde « avant » est calcule, pas lu avant le debit. Ainsi on a toujours
    avant - paye = apres a l'ecran, meme si le panier contenait une recharge
    offerte creditee juste avant les debits.
    / "Before" is computed (after + paid), so before - paid = after on screen,
      even when a free top-up was credited just before the debits.

    Les lignes legacy (Fedow) portent un uuid d'asset distant, pas un Asset
    local : elles sont ignorees ici. _carte_pour_l_ecran_de_succes ajoute leur ligne.
    / Legacy lines carry a remote asset uuid, not a local Asset: skipped here.
    _carte_pour_l_ecran_de_succes adds their row.

    APPELE PAR : _carte_pour_l_ecran_de_succes.
    AFFICHE PAR : laboutik/templates/laboutik/partial/_succes_carte.html

    :param wallet: wallet de la carte debitee
    :param lignes_debitees: tuples (article, asset, montant_centimes, payment_method)
    :return: liste de dicts, dans l'ordre de la cascade :
        name, unite (nom de la monnaie pour des points ou du temps, sinon vide),
        solde_euros (garde pour nouveau_solde), solde_avant_centimes,
        debite_centimes, solde_centimes
    """
    from collections import OrderedDict

    # Additionne ce qui a ete paye, monnaie par monnaie, dans l'ordre de la cascade
    # / Sum what was paid, currency by currency, in cascade order
    montant_paye_par_asset = OrderedDict()
    for _article, asset_de_la_ligne, montant_de_la_ligne, _moyen in lignes_debitees:
        ligne_sur_un_asset_local = isinstance(asset_de_la_ligne, Asset)
        if not ligne_sur_un_asset_local:
            continue
        if asset_de_la_ligne not in montant_paye_par_asset:
            montant_paye_par_asset[asset_de_la_ligne] = 0
        montant_paye_par_asset[asset_de_la_ligne] += montant_de_la_ligne

    soldes_apres_paiement = []
    for asset_debite, montant_paye_en_centimes in montant_paye_par_asset.items():
        solde_apres_en_centimes = WalletService.obtenir_solde(
            wallet=wallet, asset=asset_debite
        )
        # Somme presente sur la carte avant ce paiement
        # / Balance on the card before this payment
        solde_avant_en_centimes = solde_apres_en_centimes + montant_paye_en_centimes

        # Unite des montants de cette monnaie : son nom pour des points ou du
        # temps (filtre montant_dans_la_monnaie), vide pour de l'argent (euros).
        # / Unit of this currency's amounts: its name for points/time, empty for money.
        unite_de_la_monnaie = ""
        if asset_debite.category in (Asset.TIM, Asset.FID):
            unite_de_la_monnaie = asset_debite.name

        soldes_apres_paiement.append(
            {
                "name": asset_debite.name,
                "unite": unite_de_la_monnaie,
                "solde_euros": solde_apres_en_centimes / 100,
                "solde_avant_centimes": solde_avant_en_centimes,
                "debite_centimes": montant_paye_en_centimes,
                "solde_centimes": solde_apres_en_centimes,
            }
        )
    return soldes_apres_paiement


def _fed_avant_le_paiement(carte, adherent, fed_lu, fed_disponible, fed_debite):
    """
    Le FED de la carte avant la vente, pour l'écran de succès.
    / The card's FED before the sale, for the success screen.

    LOCALISATION : laboutik/views.py

    Une adhésion peut rattacher la carte au portefeuille de l'adhérent pendant la vente :
    le FED lu avant le débit ne compte alors pas celui de ce portefeuille. On le relit.
    Le FED relu a déjà subi le débit de cette vente : on le rajoute pour retrouver le
    montant d'avant la vente.
    / A membership may attach the card to the member's wallet during the sale: FED is
    read again. The new value already includes this sale's debit, so it is added back.

    :param carte: CarteCashless qui a payé
    :param adherent: dict de _declarer_adherent_au_reseau, ou None
    :param fed_lu: FED lu avant le débit, en centimes
    :param fed_disponible: bool rendu par cette lecture
    :param fed_debite: FED débité par cette vente, en centimes
    :return: tuple (fed_avant_paiement_centimes: int, fed_disponible: bool)
    """
    carte_rattachee_a_l_adherent = (
        adherent is not None and adherent["fusion_locale_autorisee"]
    )
    if not carte_rattachee_a_l_adherent:
        return fed_lu, fed_disponible

    fed_apres_paiement_centimes, fed_relu_disponible = lire_depensable_fed_frais(carte)
    return fed_apres_paiement_centimes + fed_debite, fed_relu_disponible


def _carte_pour_l_ecran_de_succes(
    carte,
    lignes_debitees,
    fed_avant_paiement_centimes,
    fed_disponible,
    fed_debite_centimes,
):
    """
    Prépare une carte pour l'écran de succès : le détail payé et son solde total.
    / Prepares a card for the success screen: paid detail and total balance.

    LOCALISATION : laboutik/views.py

    Le FED vit sur l'ancien Fedow. Il n'est PAS lu ici : l'appelant fournit sa valeur
    avant le débit (lire_depensable_fed_frais). Le solde après la vente se calcule :
    FED avant la vente - FED débité.
    / FED lives on the old Fedow and is NOT read here: the caller provides its value
    before the debit. The balance after the sale is computed.

    Le total en euros suit la même règle que le check carte : ce que la cascade de
    paiement peut encore dépenser ici (_soldes_de_la_cascade_fiduciaire), plus le FED.
    / The euro total follows the card check's rule: what the cascade can still spend.

    Le portefeuille est relu sur la carte APRÈS la vente : une adhésion peut lier une
    carte anonyme pendant le paiement, et son portefeuille éphémère est alors fusionné
    dans celui de l'adhérent.
    / The wallet is read from the card AFTER the sale: a membership may link an
    anonymous card, merging its ephemeral wallet into the member's.

    APPELÉ PAR : PaiementViewSet (paiement NFC, complément, 2ᵉ carte)
    AFFICHÉ PAR : laboutik/templates/laboutik/partial/_succes_carte.html

    :param carte: CarteCashless qui a payé
    :param lignes_debitees: tuples (article, asset, montant_centimes, payment_method)
    :param fed_avant_paiement_centimes: FED de la carte avant le débit (int)
    :param fed_disponible: bool rendu par lire_depensable_fed_frais
    :param fed_debite_centimes: FED débité par cette vente sur cette carte (int)
    :return: dict {numero_imprime, soldes, solde_total_centimes, reseau_indisponible}
    """
    carte.refresh_from_db()
    wallet_de_la_carte = _obtenir_ou_creer_wallet(carte)

    soldes_de_la_carte = _calculer_soldes_apres_paiement(
        wallet=wallet_de_la_carte,
        lignes_debitees=lignes_debitees,
    )

    fed_apres_paiement_centimes = fed_avant_paiement_centimes - fed_debite_centimes
    if fed_debite_centimes > 0:
        soldes_de_la_carte.append(
            {
                # Nom de marque, non traduit, comme au check carte.
                # / Brand name, not translated, as on the card check.
                "name": "TiBillet",
                "unite": "",
                "solde_euros": fed_apres_paiement_centimes / 100,
                "solde_avant_centimes": fed_avant_paiement_centimes,
                "debite_centimes": fed_debite_centimes,
                "solde_centimes": fed_apres_paiement_centimes,
            }
        )

    assets_accessibles = AssetService.obtenir_assets_accessibles(connection.tenant)
    soldes_locaux_restants = _soldes_de_la_cascade_fiduciaire(
        wallet_de_la_carte, assets_accessibles
    )
    solde_total_centimes = fed_apres_paiement_centimes
    for solde_local_en_centimes in soldes_locaux_restants.values():
        solde_total_centimes += solde_local_en_centimes

    # fed_disponible vaut aussi False pour un lieu qui n'a pas d'ancien Fedow : il n'y
    # a alors aucune panne à signaler au caissier.
    # / fed_disponible is also False for a venue without the old Fedow: nothing to report.
    reseau_indisponible = (
        not fed_disponible and FedowConfig.get_solo().can_fedow()
    )

    # Le numero imprime, jamais le tag NFC : l'ecran est visible par le client.
    # / Printed number, never the NFC tag: the screen is visible to the customer.
    return {
        "numero_imprime": carte.number,
        "soldes": soldes_de_la_carte,
        "solde_total_centimes": solde_total_centimes,
        "reseau_indisponible": reseau_indisponible,
    }


def _debiter_legacy(carte, tag_id_carte_primaire, montant_centimes, uuid_transaction):
    """
    Débite le FED d'une carte sur l'ancien Fedow, par la carte et une carte primaire du lieu.
    Renvoie la transaction, moyen de paiement DÉJÀ résolu.
    / Debits a card's FED on the old Fedow, through the card and a venue primary card.

    LOCALISATION : laboutik/views.py

    UN SEUL CHEMIN POUR TOUTES LES CARTES, liées ou anonymes, comme LaBoutik V1 : aucune
    signature de personne, la clé API du lieu suffit. L'ancien Fedow vérifie que la carte
    primaire est bien une carte primaire de ce lieu, et que le portefeuille débité est
    celui de la carte.
    / One path for every card, linked or anonymous, like LaBoutik V1: no person signature.

    FLUX :
    1. Lire la fiche de la carte (`NFCcard.retrieve`) : uuid de son portefeuille et jeton FED.
    2. Débiter le FED (`transaction.to_place`, `POST transaction/`) : UNE transaction. Le FED
       est la seule monnaie de l'ancien Fedow dépensable dans un lieu V2
       (`_jeton_fed_de_la_fiche`). Moyen de paiement : `STRIPE_FED` (monnaie fédérée, gérée
       par la coopérative).

    Lève une Exception si le débit échoue (pas de carte primaire, solde insuffisant, refus de
    l'ancien Fedow, réseau injoignable) : fail-fast, AUCUN débit partiel.
    / Raises on failure: fail-fast, NO partial debit.

    APPELÉ PAR : la caisse (PaiementViewSet : paiement NFC, complément, 2ᵉ carte) et la
    tireuse (controlvanne/billing.py, `facturer_tirage`).

    :param carte: CarteCashless du client
    :param tag_id_carte_primaire: tag NFC de la carte primaire (caissier, ou tireuse)
    :param montant_centimes: int — montant à débiter
    :param uuid_transaction: UUID de la vente (traçabilité Lespass ↔ ancien Fedow)
    :return: liste d'UN tuple (asset_uuid, montant_centimes, payment_method,
        uuid_de_la_transaction). L'uuid de la transaction distante sert au règlement de la
        vente (`reference_externe`) et au journal d'incident.
    """
    if not tag_id_carte_primaire:
        raise Exception("Débit legacy : aucune carte primaire pour signer le débit")
    # L'ancien Fedow accepte un montant nul : on ne lui envoie jamais.
    # / The old Fedow accepts a zero amount: never send one.
    if montant_centimes <= 0:
        raise Exception(f"Débit legacy : montant invalide ({montant_centimes})")

    fedow_api = FedowAPI()
    fiche_de_la_carte = fedow_api.NFCcard.retrieve(carte.tag_id)
    jeton_fed = _jeton_fed_de_la_fiche(fiche_de_la_carte)
    if jeton_fed is None or jeton_fed["value"] < montant_centimes:
        raise Exception(
            f"Débit legacy : FED insuffisant sur la carte {carte_courte(carte.tag_id)} "
            f"pour {montant_centimes} centimes"
        )

    transaction = fedow_api.transaction.to_place(
        amount=montant_centimes,
        asset=jeton_fed["asset_uuid"],
        wallet=fiche_de_la_carte["wallet"]["uuid"],
        user_card_firstTagId=carte.tag_id,
        primary_card_fisrtTagId=tag_id_carte_primaire,
        comment=f"Vente {uuid_transaction}",
        metadata={"uuid_transaction": str(uuid_transaction)},
    )
    return [
        (
            transaction["asset"],
            transaction["amount"],
            PaymentMethod.STRIPE_FED,
            transaction["uuid"],
        )
    ]


class CarteVideeSurLAncienFedowReponseIllisible(Exception):
    """
    La carte EST vidée sur l'ancien Fedow (`card/refund` a réussi), mais la caisse ne
    sait pas lire ce qui a été repris (catégorie ou nom d'une monnaie).
    / The card IS emptied on the old Fedow, but the register cannot read what was
    taken back.

    LOCALISATION : laboutik/views.py

    Elle est distincte de toute autre erreur de l'ancien Fedow : après elle, la carte
    est vidée là-bas et un nouvel essai ne rendrait jamais cet argent. La caisse ne
    doit donc pas dire « rien n'a été fait : réessayez », mais la vérité : vidée sur
    l'ancien Fedow, pas en local, incident enregistré.
    / Distinct from any other old-Fedow error: the card is emptied there and a retry
    would never give this money back. The screen must tell the truth.

    LEVÉE PAR : _vider_la_carte_sur_l_ancien_fedow (après avoir journalisé l'INCIDENT)
    ATTRAPÉE PAR : PaiementViewSet.vider_carte
    """


def _vider_la_carte_sur_l_ancien_fedow(carte_client, tag_id_carte_primaire, vider_et_delier):
    """
    Vide la carte du client sur l'ancien Fedow (serveur distant), AVANT le Fedow local.
    / Empties the customer card on the old Fedow (remote server), BEFORE the local Fedow.

    LOCALISATION : laboutik/views.py

    Appel réseau : à faire HORS de toute transaction de base. Un vidage distant ne
    s'annule pas.
    / Network call: OUTSIDE any database transaction. A remote emptying cannot be undone.

    - Lieu non relié à l'ancien Fedow : rien n'est appelé, rend None. On teste
      `can_fedow()` AVANT de créer `FedowAPI` : sur un lieu sans place Fedow, sa
      création lancerait une création de place sur le serveur.
    - Carte inconnue de l'ancien Fedow (réponse 404, `CarteInconnueDeFedow`) : rend
      None, la caisse vide le Fedow local seul.
    - Carte connue : elle est TOUJOURS envoyée à `card/refund`, même sans solde
      là-bas : sinon « vider et délier » (VOID) ne la délierait jamais. Rend la liste
      des transactions reprises (vide si la carte n'avait rien là-bas).
    - `card/refund` réussit, puis ce qui a été repris est illisible : INCIDENT
      journalisé, puis `CarteVideeSurLAncienFedowReponseIllisible` (la carte EST vidée
      là-bas).
    - Toute autre erreur (serveur injoignable, refus) remonte : rien n'est fait.
    / Venue not linked or card unknown (404): None. Known card: always sent to
      card/refund, returns the (possibly empty) list. Refund done but unreadable:
      INCIDENT logged, then CarteVideeSurLAncienFedowReponseIllisible. Any other error
      is raised.

    La même carte primaire sert aux deux Fedow : son tag est envoyé tel quel.
    / The same primary card is used for both Fedow servers.

    APPELÉ PAR : PaiementViewSet.vider_carte

    :param carte_client: CarteCashless à vider
    :param tag_id_carte_primaire: tag de la carte primaire du caissier
    :param vider_et_delier: True → action VOID (délie aussi la carte), sinon REFUND
    :return: None si la carte n'est pas envoyée à l'ancien Fedow ; sinon une liste
        de dicts, un par transaction REFUND de l'ancien Fedow :
        {"uuid", "asset" (uuid de la monnaie distante), "montant" (centimes),
        "categorie" ("TLF" monnaie locale du lieu, "TNF" jetons cadeau, "FED"),
        "nom" (nom de la monnaie), "code_monnaie" (ex. "EUR", ou "" si inconnu)}
    :raises CarteVideeSurLAncienFedowReponseIllisible: carte vidée là-bas, réponse
        illisible
    :raises Exception: l'ancien Fedow échoue, rien n'est fait
    """
    if not FedowConfig.get_solo().can_fedow():
        return None

    fedow_api = FedowAPI()
    try:
        fedow_api.NFCcard.retrieve(carte_client.tag_id)
    except CarteInconnueDeFedow:
        return None

    reponse_du_vidage = fedow_api.NFCcard.refund(
        user_card_firstTagId=carte_client.tag_id,
        primary_card_fisrtTagId=tag_id_carte_primaire,
        void=vider_et_delier,
    )
    transactions_rendues = reponse_du_vidage["serialized_transactions"]

    # La catégorie et le nom de chaque monnaie reprise se lisent dans le portefeuille
    # d'avant le vidage, rendu dans la même réponse (aucun appel réseau de plus). Les
    # transactions du vrai serveur n'ont pas de fiche de monnaie.
    # / Each currency's category and name are read in the before-refund wallet.
    jeton_avant_le_vidage_par_monnaie = {}
    portefeuille_avant_le_vidage = reponse_du_vidage.get("before_refund_serialized_wallet") or {}
    for jeton in portefeuille_avant_le_vidage.get("tokens", []):
        jeton_avant_le_vidage_par_monnaie[str(jeton["asset_uuid"])] = jeton

    transactions_de_l_ancien_fedow = []
    try:
        for transaction_rendue in transactions_rendues:
            jeton_avant_le_vidage = jeton_avant_le_vidage_par_monnaie.get(
                str(transaction_rendue["asset"])
            )
            if jeton_avant_le_vidage is not None:
                categorie = jeton_avant_le_vidage["asset_category"]
                nom_de_la_monnaie = jeton_avant_le_vidage.get("asset_name") or ""
                fiche_de_la_monnaie = jeton_avant_le_vidage.get("asset") or {}
                code_de_la_monnaie = fiche_de_la_monnaie.get("currency_code") or ""
            else:
                # Monnaie absente du portefeuille renvoyé : on demande sa fiche.
                # / Currency missing from the returned wallet: ask for its record.
                fiche_de_la_monnaie = fedow_api.asset.retrieve(str(transaction_rendue["asset"]))
                categorie = fiche_de_la_monnaie["category"]
                nom_de_la_monnaie = fiche_de_la_monnaie["name"]
                code_de_la_monnaie = fiche_de_la_monnaie.get("currency_code") or ""
            transactions_de_l_ancien_fedow.append(
                {
                    "uuid": transaction_rendue["uuid"],
                    "asset": transaction_rendue["asset"],
                    "montant": transaction_rendue["amount"],
                    "categorie": categorie,
                    "nom": nom_de_la_monnaie,
                    "code_monnaie": code_de_la_monnaie,
                }
            )
    except Exception as erreur_de_lecture:
        # La carte EST vidée sur l'ancien Fedow, mais on ne sait pas lire ce qui a été
        # repris : rien n'est écrit en local, régularisation à la main.
        # / The card IS emptied on the old Fedow, but the result cannot be read.
        uuids_des_transactions = []
        for transaction_rendue in transactions_rendues:
            uuids_des_transactions.append(str(transaction_rendue["uuid"]))
        logger.error(
            f"INCIDENT ancien Fedow vidé, catégories illisibles — "
            f"carte={carte_courte(carte_client.tag_id)} "
            f"transactions_ancien_fedow={', '.join(uuids_des_transactions)} : "
            f"régularisation manuelle requise. ({erreur_de_lecture})"
        )
        raise CarteVideeSurLAncienFedowReponseIllisible(
            f"Carte {carte_courte(carte_client.tag_id)} vidée sur l'ancien Fedow, réponse illisible."
        ) from erreur_de_lecture

    return transactions_de_l_ancien_fedow


def _ecrire_la_vente_du_vidage(
    request,
    point_de_vente,
    carte_client,
    client_de_la_vente,
    transactions_locales,
    transactions_de_l_ancien_fedow,
):
    """
    Écrit la vente `VIDAGE_CARTE` d'un vidage de carte :
    - un règlement POSITIF par remboursement d'argent, puis un règlement espèces de
      MOINS le total rendu ;
    - par transaction de jetons cadeau repris : un règlement « jetons » (LG) POSITIF
      et un article « Jetons cadeau repris au vidage » du même montant.
    / Writes the card-emptying sale: one POSITIVE payment per money refund, then minus
    the total in cash; per gift-token transaction, a positive LG payment and a "gift
    tokens taken back" item of the same amount.

    LOCALISATION : laboutik/views.py

    À appeler DANS le `transaction.atomic()` du vidage local. L'appelant encaisse la
    vente (`encaisser_vente`) en dernier.
    / Call INSIDE the local emptying atomic block. The caller settles the sale last.

    Règlements :
    - transaction locale (`fedow_core`) : son uuid dans `fedow_transaction_uuid` ;
    - transaction de l'ancien Fedow (serveur distant) : son uuid dans
      `reference_externe` ;
    - monnaie locale du lieu → `LE`, monnaie fédérée → `SF`, jetons cadeau → `LG` ;
      chacun avec sa monnaie et la carte.
    Jetons cadeau : des jetons perdus annulent la dette du lieu envers le porteur
    (D8 bis). Aucun argent ne sort du tiroir pour eux. L'article « Jetons cadeau
    repris au vidage » (produit système, `NOM_JETONS_CADEAU_REPRIS_AU_VIDAGE`) est hors
    chiffre d'affaires, TVA 0, quantité 1, prix = montant, sans carte ni monnaie ; le
    plan comptable le reconnaît par son nom (623400). Les deux égalités tiennent :
    Σ règlements = Σ articles = le total des jetons repris.
    Une carte qui n'a QUE des jetons cadeau écrit aussi sa vente (aucun règlement
    espèces). Aucun argent ni aucun jeton repris : AUCUNE vente.
    / Local uuid in fedow_transaction_uuid, remote uuid in reference_externe. Gift
    tokens: lost tokens cancel the venue's debt (D8 bis): LG payment + off-revenue,
    0-VAT item. A card with tokens only also writes its sale; nothing taken back → no
    sale.

    APPELÉ PAR : PaiementViewSet.vider_carte

    :param client_de_la_vente: le titulaire de la carte, lu AVANT le vidage (« vider et
        délier » le retire de la carte)
    :param transactions_locales: les `Transaction` REFUND du Fedow local
    :param transactions_de_l_ancien_fedow: les dicts de `_vider_la_carte_sur_l_ancien_fedow`
    :return: la `Vente` EN_ATTENTE, ou None s'il n'y a rien de repris
    """
    # Les remboursements d'argent et les jetons cadeau repris, des deux Fedow :
    # (moyen, montant, asset, portefeuille, uuid local, référence distante).
    # / Money refunds and gift tokens taken back, from both Fedow servers.
    remboursements_d_argent = []
    jetons_cadeau_repris = []
    for transaction_locale in transactions_locales:
        categorie_locale = transaction_locale.asset.category
        if categorie_locale == Asset.TNF:
            jetons_cadeau_repris.append(
                (
                    PaymentMethod.LOCAL_GIFT,
                    transaction_locale.amount,
                    transaction_locale.asset.uuid,
                    transaction_locale.sender,
                    transaction_locale.uuid,
                    "",
                )
            )
            continue
        if categorie_locale == Asset.TLF:
            moyen_du_reglement = PaymentMethod.LOCAL_EURO
        elif categorie_locale == Asset.FED:
            moyen_du_reglement = PaymentMethod.STRIPE_FED
        else:
            continue
        remboursements_d_argent.append(
            (
                moyen_du_reglement,
                transaction_locale.amount,
                transaction_locale.asset.uuid,
                transaction_locale.sender,
                transaction_locale.uuid,
                "",
            )
        )
    for transaction_distante in transactions_de_l_ancien_fedow:
        categorie_distante = transaction_distante["categorie"]
        if categorie_distante == "TNF":
            moyen_du_reglement = PaymentMethod.LOCAL_GIFT
        elif categorie_distante == "TLF":
            moyen_du_reglement = PaymentMethod.LOCAL_EURO
        elif categorie_distante == "FED":
            moyen_du_reglement = PaymentMethod.STRIPE_FED
        else:
            continue
        reglement_de_la_transaction_distante = (
            moyen_du_reglement,
            transaction_distante["montant"],
            transaction_distante["asset"],
            None,
            None,
            str(transaction_distante["uuid"]),
        )
        if categorie_distante == "TNF":
            jetons_cadeau_repris.append(reglement_de_la_transaction_distante)
        else:
            remboursements_d_argent.append(reglement_de_la_transaction_distante)

    argent_rendu_en_centimes = 0
    for remboursement_d_argent in remboursements_d_argent:
        montant_rembourse = remboursement_d_argent[1]
        argent_rendu_en_centimes += montant_rembourse
    rien_n_est_repris = argent_rendu_en_centimes == 0 and len(jetons_cadeau_repris) == 0
    if rien_n_est_repris:
        return None

    vente = ouvrir_vente(
        origine=SaleOrigin.LABOUTIK,
        nature=Vente.Nature.VIDAGE_CARTE,
        point_de_vente=point_de_vente,
        operateur=_operateur_de_la_caisse(request),
        client=client_de_la_vente,
        carte=carte_client,
    )
    for (
        moyen_du_reglement,
        montant_rembourse,
        uuid_de_la_monnaie,
        portefeuille_de_la_carte,
        uuid_de_la_transaction_locale,
        reference_distante,
    ) in remboursements_d_argent + jetons_cadeau_repris:
        ajouter_reglement(
            vente,
            moyen=moyen_du_reglement,
            montant=montant_rembourse,
            asset=uuid_de_la_monnaie,
            carte=carte_client,
            wallet=portefeuille_de_la_carte,
            fedow_transaction_uuid=uuid_de_la_transaction_locale,
            reference_externe=reference_distante,
        )

    # Les jetons cadeau repris : un article par transaction, du même montant, hors
    # chiffre d'affaires, TVA 0. La ligne ne porte pas de moyen (Q-H2) : le règlement
    # « jetons » (LG) le porte. Le plan comptable et le rapport reconnaissent cet
    # article par son produit système (`NOM_JETONS_CADEAU_REPRIS_AU_VIDAGE`).
    # / Gift tokens taken back: one item per transaction, off revenue, 0 VAT; no method
    # on the line, the LG payment carries it.
    if jetons_cadeau_repris:
        tarif_vendu_des_jetons_repris = tarif_vendu_d_un_produit_systeme(
            NOM_JETONS_CADEAU_REPRIS_AU_VIDAGE
        )
        for jeton_cadeau_repris in jetons_cadeau_repris:
            montant_des_jetons_repris = jeton_cadeau_repris[1]
            ajouter_article(
                vente,
                pricesold=tarif_vendu_des_jetons_repris,
                quantite=Decimal("1"),
                prix_unitaire=montant_des_jetons_repris,
                taux_tva=Decimal("0"),
                hors_chiffre_affaires=True,
                status=LigneArticle.VALID,
                point_de_vente=point_de_vente,
            )

    # L'argent sort du tiroir : un seul règlement espèces, négatif. Une carte qui n'a
    # que des jetons cadeau ne rend aucun argent : pas de règlement espèces.
    # / Cash leaves the drawer: one negative cash payment, none for tokens only.
    if argent_rendu_en_centimes != 0:
        ajouter_reglement(
            vente,
            moyen=PaymentMethod.CASH,
            montant=-argent_rendu_en_centimes,
        )
    return vente


def _ligne_de_vidage(nom_de_la_monnaie, montant_centimes, categorie, code_de_la_monnaie):
    """
    Une ligne de l'aperçu, de l'écran de succès ou du reçu d'un vidage de carte : une
    monnaie reprise, sur un des deux Fedow.
    / One line of a card-emptying preview, success screen or receipt.

    LOCALISATION : laboutik/views.py

    Seules la monnaie locale (TLF) et la monnaie fédérée (FED) sont de l'argent rendu.
    Les jetons cadeau (TNF) sont repris, sans argent.
    `currency_code` porte le nom attendu par le filtre `cents_to_asset`.
    / Only TLF and FED are money given back. Gift tokens (TNF) carry no money.

    APPELÉ PAR : vider_carte_preview, vider_carte
    """
    return SimpleNamespace(
        nom=nom_de_la_monnaie,
        montant_centimes=montant_centimes,
        est_de_l_argent_rendu=categorie in (Asset.TLF, Asset.FED),
        est_un_jeton_cadeau=categorie == Asset.TNF,
        currency_code=code_de_la_monnaie,
    )


def _lire_la_carte_sur_l_ancien_fedow(carte_client):
    """
    Lit, SANS RIEN DÉBITER, ce que le vidage reprendrait sur l'ancien Fedow.
    / Reads, WITHOUT DEBITING, what the emptying would take back on the old Fedow.

    LOCALISATION : laboutik/views.py

    Lecture : `NFCcard.retrieve(tag_id)` (GET `card/{tag_id}/`, le « check carte » de
    l'ancien Fedow). On garde les jetons que `card/refund` reprendrait
    (../Fedow/fedow_core/serializers.py, `CardRefundOrVoidValidator`) : solde positif,
    et monnaie fédérée, ou monnaie locale / jetons cadeau créés par CE lieu (monnaie
    dont le portefeuille d'origine est celui du lieu sur l'ancien Fedow).
    / Keeps the tokens card/refund would take: FED, or the venue's own TLF / TNF.

    EFFET DE BORD ACCEPTÉ : les validateurs de `fedow_connect` écrivent des miroirs
    locaux (portefeuille, fiche de monnaie, empreinte de transaction), comme pour la
    vidange elle-même.
    / Accepted side effect: fedow_connect validators write local mirrors.

    APPELÉ PAR : PaiementViewSet.vider_carte_preview

    :param carte_client: CarteCashless scannée
    :return: SimpleNamespace(
        statut : "absente" (lieu non relié, ou carte inconnue là-bas : réponse 404),
                 "injoignable" (toute autre erreur) ou "connue",
        jetons : liste des jetons repris (dicts `TokenValidator`), vide sauf "connue")
    """
    # On teste `can_fedow()` AVANT de créer `FedowAPI` : sur un lieu sans place Fedow,
    # sa création lancerait une création de place sur le serveur.
    # / Check can_fedow() BEFORE building FedowAPI.
    configuration_fedow = FedowConfig.get_solo()
    if not configuration_fedow.can_fedow():
        return SimpleNamespace(statut="absente", jetons=[])

    try:
        fiche_de_la_carte = FedowAPI().NFCcard.retrieve(carte_client.tag_id)
    except CarteInconnueDeFedow:
        return SimpleNamespace(statut="absente", jetons=[])
    except Exception as erreur_de_lecture:
        logger.warning(
            f"Aperçu du vidage : ancien Fedow injoignable pour la carte "
            f"{carte_courte(carte_client.tag_id)} : {erreur_de_lecture}"
        )
        return SimpleNamespace(statut="injoignable", jetons=[])

    portefeuille_du_lieu = str(configuration_fedow.fedow_place_wallet_uuid)
    jetons_repris = []
    for jeton in fiche_de_la_carte["wallet"]["tokens"]:
        if jeton["value"] <= 0:
            continue
        categorie = jeton["asset_category"]
        monnaie_du_lieu = str(jeton["asset"].get("wallet_origin")) == portefeuille_du_lieu
        est_repris = categorie == Asset.FED or (
            categorie in (Asset.TLF, Asset.TNF) and monnaie_du_lieu
        )
        if est_repris:
            jetons_repris.append(jeton)
    return SimpleNamespace(statut="connue", jetons=jetons_repris)


def _lire_les_soldes_restants_sur_l_ancien_fedow(carte_client):
    """
    Lit, APRÈS un vidage, ce qui reste réellement sur la carte dans l'ancien Fedow :
    une ligne par monnaie.
    / Reads, AFTER an emptying, what really remains on the card in the old Fedow: one
    line per currency.

    LOCALISATION : laboutik/views.py

    Lecture seule : `NFCcard.retrieve(tag_id)` (GET `card/{tag_id}/`). On garde TOUS les
    jetons positifs du portefeuille de la carte : ceux que le vidage ne reprend pas
    (monnaie d'un autre lieu, par exemple) restent sur la carte. Deux monnaies
    différentes ne sont jamais additionnées : une ligne par jeton.
    / Read only. Keeps ALL positive tokens; two currencies are never added together.

    APPELÉ PAR : PaiementViewSet.vider_carte (écran final A « vider »)

    :param carte_client: CarteCashless vidée
    :return: SimpleNamespace(
        statut : "absente" (lieu non relié, ou carte inconnue là-bas : rien n'y reste),
                 "injoignable" (toute autre erreur : le solde est inconnu) ou "connue",
        lignes : liste de `_ligne_de_vidage` (vide sauf "connue"))
    """
    # On teste `can_fedow()` AVANT de créer `FedowAPI` : sur un lieu sans place Fedow,
    # sa création lancerait une création de place sur le serveur.
    # / Check can_fedow() BEFORE building FedowAPI.
    if not FedowConfig.get_solo().can_fedow():
        return SimpleNamespace(statut="absente", lignes=[])

    try:
        fiche_de_la_carte = FedowAPI().NFCcard.retrieve(carte_client.tag_id)
        lignes_restantes = []
        for jeton in fiche_de_la_carte["wallet"]["tokens"]:
            if jeton["value"] <= 0:
                continue
            fiche_de_la_monnaie = jeton.get("asset") or {}
            lignes_restantes.append(
                _ligne_de_vidage(
                    jeton["asset_name"],
                    jeton["value"],
                    jeton["asset_category"],
                    fiche_de_la_monnaie.get("currency_code") or "",
                )
            )
    except CarteInconnueDeFedow:
        return SimpleNamespace(statut="absente", lignes=[])
    except Exception as erreur_de_lecture:
        logger.warning(
            f"Nouveau solde après vidage : ancien Fedow injoignable pour la carte "
            f"{carte_courte(carte_client.tag_id)} : {erreur_de_lecture}"
        )
        return SimpleNamespace(statut="injoignable", lignes=[])

    return SimpleNamespace(statut="connue", lignes=lignes_restantes)


def _relire_les_transactions_de_l_ancien_fedow(uuids_postes):
    """
    Relit sur l'ancien Fedow les transactions d'un vidage, pour le reçu.
    / Re-reads a card-emptying's transactions on the old Fedow, for the receipt.

    LOCALISATION : laboutik/views.py

    Le navigateur ne poste que des uuid : les montants, les monnaies et le
    destinataire viennent TOUJOURS de l'ancien Fedow (un montant posté se falsifie).
    On ne garde qu'une transaction de remboursement (REFUND ou VOID) reçue par le
    portefeuille du lieu. Tout autre uuid (inconnu, d'un autre lieu, pas un
    remboursement, mal formé, en double) est ignoré.
    / Only uuids are posted: amounts always come from the old Fedow. Only refunds
    received by the venue's wallet are kept; any other uuid is ignored.

    APPELÉ PAR : PaiementViewSet.vider_carte_imprimer_recu

    :param uuids_postes: les uuid postés par le formulaire d'impression
    :return: liste de dicts {"uuid", "montant", "categorie", "nom", "code_monnaie"}
    :raises Exception: l'ancien Fedow ne répond pas, ou répond mal. Le reçu n'est
        alors pas imprimé : jamais de reçu partiel.
    """
    if not uuids_postes:
        return []

    # Lieu non relié : aucune transaction de l'ancien Fedow n'est la sienne.
    # / Venue not linked: no old Fedow transaction belongs to it.
    configuration_fedow = FedowConfig.get_solo()
    if not configuration_fedow.can_fedow():
        return []

    fedow_api = FedowAPI()
    portefeuille_du_lieu = str(configuration_fedow.fedow_place_wallet_uuid)
    actions_de_remboursement = (TransactionValidator.REFUND, TransactionValidator.VOID)
    uuids_deja_lus = set()
    transactions_relues = []
    for uuid_poste in uuids_postes:
        try:
            uuid_de_la_transaction = str(uuid_module.UUID(str(uuid_poste)))
        except ValueError:
            continue
        if uuid_de_la_transaction in uuids_deja_lus:
            continue
        uuids_deja_lus.add(uuid_de_la_transaction)

        transaction_relue = fedow_api.transaction.retrieve(uuid_de_la_transaction)

        # CONTRAINTE : `TransactionFedow.retrieve` ne lève pas d'exception. Il rend les
        # données validées (un dict), OU le dict des erreurs de validation, OU le code
        # HTTP (un entier). 404 = transaction inconnue : ignorée. Tout le reste qui
        # n'est pas une transaction lisible est une panne : le reçu est refusé.
        # / TransactionFedow.retrieve never raises: it returns validated data, OR the
        # validation errors, OR the HTTP status code. 404 is ignored; anything else
        # unreadable is a failure.
        if transaction_relue == 404:
            continue
        transaction_lisible = isinstance(transaction_relue, dict) and isinstance(
            transaction_relue.get("amount"), int
        )
        if not transaction_lisible:
            raise Exception(
                f"Ancien Fedow : transaction {uuid_de_la_transaction} illisible "
                f"({transaction_relue})"
            )

        if transaction_relue.get("action") not in actions_de_remboursement:
            continue
        if str(transaction_relue.get("receiver")) != portefeuille_du_lieu:
            continue

        fiche_de_la_monnaie = fedow_api.asset.retrieve(str(transaction_relue["asset"]))
        categorie = fiche_de_la_monnaie["category"]
        if categorie not in (Asset.TLF, Asset.FED, Asset.TNF):
            continue
        transactions_relues.append(
            {
                "uuid": uuid_de_la_transaction,
                "montant": transaction_relue["amount"],
                "categorie": categorie,
                "nom": fiche_de_la_monnaie["name"],
                "code_monnaie": fiche_de_la_monnaie.get("currency_code") or "",
            }
        )
    return transactions_relues


def _render_erreur_toast(request, msg):
    """
    Rend un partial d'erreur compatible avec le pattern POS (toast dans #messages).
    / Renders an error partial compatible with POS toast pattern (in #messages).
    """
    contexte = {
        "msg_type": "warning",
        "msg_content": str(msg),
    }
    return render(request, "laboutik/partial/hx_messages.html", contexte)


def _valider_acces_au_point_de_vente(request, uuid_pv):
    """
    Vérifie que le responsable de la caisse a accès au point de vente demandé.
    Checks that the register's manager has access to the requested point of sale.

    LOCALISATION : laboutik/views.py

    Le responsable est lu dans la session (laboutik/session_caisse.py), jamais
    dans un paramètre envoyé par le navigateur. La permission
    HasResponsableCaisseEnSession garantit qu'il y en a un.
    / The manager comes from the session; the permission guarantees there is one.

    :param request: la requête
    :param uuid_pv: UUID du point de vente
    :raises PermissionDenied: si le responsable n'a pas accès au PV
    """
    responsable = responsable_de_la_session(request)
    pv_autorise = responsable.points_de_vente.filter(uuid=uuid_pv).exists()
    if not pv_autorise:
        logger.warning(
            f"Responsable de caisse {uuid_court(responsable.uuid)} n'a pas accès au PV {uuid_pv}"
        )
        raise PermissionDenied(_("Accès non autorisé à ce point de vente"))


# Constantes : methodes de caisse qui representent des recharges cashless
# Constants: POS methods that represent cashless top-ups
#
# TROIS TYPES DE RECHARGE :
# - RE (Recharge Euros) : le client PAIE en especes/CB pour recevoir de la monnaie locale (TLF)
# - RC (Recharge Cadeau) : le caissier OFFRE de la monnaie cadeau (TNF) — pas de paiement
# - TM (Recharge Temps) : le caissier OFFRE du temps (TIM) — pas de paiement
#
# THREE TYPES OF TOP-UP:
# - RE (Euro top-up): the client PAYS cash/card to receive local currency (TLF)
# - RC (Gift top-up): the cashier GIVES gift currency (TNF) — no payment
# - TM (Time top-up): the cashier GIVES time currency (TIM) — no payment
METHODES_RECHARGE = (
    Product.RECHARGE_EUROS,
    Product.RECHARGE_CADEAU,
    # Product.RECHARGE_TEMPS,
)

# Recharges payantes : le client doit payer (especes, CB, cheque)
# Paid top-ups: the client must pay (cash, card, check)
METHODES_RECHARGE_PAYANTES = (Product.RECHARGE_EUROS,)

# Recharges gratuites : credit automatique, pas de paiement demande
# Free top-ups: auto-credit, no payment asked
METHODES_RECHARGE_GRATUITES = (Product.RECHARGE_CADEAU,)  # , Product.RECHARGE_TEMPS) — la virgule garde un tuple / trailing comma keeps a tuple


# Pictogramme de la tuile « Recharger » selon le type de recharge.
# Les noms sont ceux de cotton/V2/bt/paiement.html.
# / Top-up tile pictogram per top-up type (names from cotton/V2/bt/paiement.html).
ICONES_RECHARGE = {
    Product.RECHARGE_EUROS: "coins",
    Product.RECHARGE_CADEAU: "gift",
#    Product.RECHARGE_TEMPS: "clock",
}


def _produits_de_recharge_du_lieu():
    """
    Les produits de recharge utilisables dans ce lieu, avec leurs tarifs en euros.
    / The top-up products usable in this venue, with their EUR prices.

    LOCALISATION : laboutik/views.py

    REGLE (decision du 2026-09-18) : la recharge est possible depuis TOUS les
    points de vente, pas seulement ceux qui contiennent le produit (Cashless).
    La vente reste enregistree sur le point de vente ou elle a lieu.
    MAIS : seul un responsable en « mode recharge » peut recharger (voir
    _le_responsable_peut_recharger).
    / Top-ups are allowed from EVERY POS, not only those holding the product,
    but only for a cashier in top-up mode.

    Un produit est retenu s'il est publie, non archive, et lie a un Asset
    actif et non archive (meme regle que l'ecran de vente).
    / Kept if published, not archived, linked to an active non-archived Asset.

    Utilise par / Used by :
    - _construire_contexte_recharge() : les tuiles « Recharger »
    - _extraire_articles_du_panier() : accepte ces produits hors M2M du PV

    :return: QuerySet de Product, avec l'attribut prix_euros (liste de Price)
    """
    tarifs_en_euros = Prefetch(
        "prices",
        queryset=Price.objects.filter(publish=True, asset__isnull=True).order_by(
            "order"
        ),
        to_attr="prix_euros",
    )
    return (
        Product.objects.filter(
            methode_caisse__in=METHODES_RECHARGE,
            publish=True,
            archive=False,
            asset__isnull=False,
            asset__archive=False,
            asset__active=True,
        )
        .select_related("asset")
        .prefetch_related(tarifs_en_euros)
        .order_by("poids", "name")
    )


def _construire_contexte_recharge(
    carte,
    point_de_vente,
    uuid_produit_choisi="",
    uuid_prix_choisi="",
    montant_libre_saisi=None,
    uuids_des_ajouts=None,
    valider_le_cumul=False,
):
    """
    Prepare les donnees de la zone « Recharger » de la popup check carte.
    / Builds the data of the "Top up" zone of the card check popup.

    LOCALISATION : laboutik/views.py

    La zone avance par etapes. Chaque clic renvoie la zone entiere,
    recalculee ici (HTMX en POST, pas d'etat cote JS) :
    1. Choisir QUOI : une tuile par produit de recharge du lieu
       (monnaie locale RE, cadeau RC, temps TM), depuis n'importe quel PV,
       si le responsable est en mode recharge (sinon retour_carte passe None).
    2. Choisir COMBIEN : des boutons « +1 », « +5 », « +10 » (les tarifs fixes du
       produit). Chaque appui ajoute son montant au cumul. Le serveur relit la
       liste des appuis a chaque fois (uuids_des_ajouts) : le total affiche est
       toujours calcule ici. Un bouton « Effacer » remet le cumul a zero.
       Un appui sur le cumul (valider_le_cumul) passe a l'etape 4.
    3. Montant libre : un champ de saisie (seulement si le tarif est libre).
    4. Confirmer : le montant, le solde apres recharge, puis
       - RE (payante) : les tuiles des moyens de paiement du point de vente ;
       - RC / TM (offertes) : un bouton « Offrir ».
    La recharge elle-meme n'est PAS faite ici : les boutons de l'etape 4
    postent vers payer() ou identifier_client(), qui existent deja.
    La vente garde le detail : une ligne par tarif, avec sa quantite
    (deux appuis sur « +5 » = 2 x le tarif « 5 »).
    / The zone moves step by step (what, how much, free amount, confirm).
    "+1 / +5 / +10" taps add up; the server recomputes the total from the list
    of taps. The top-up itself is done by the existing payer() / identifier_client().
    The sale keeps one line per price, with its quantity.

    Utilise par / Used by : PaiementViewSet.retour_carte() et
    PaiementViewSet.recharge_carte() → laboutik/partial/hx_card_recharge.html

    :param carte: CarteCashless scannee
    :param point_de_vente: PointDeVente courant, ou None (pas de recharge alors).
        retour_carte() passe None si le responsable n'est pas en mode recharge
        (voir _le_responsable_peut_recharger).
    :param uuid_produit_choisi: uuid (str) du produit choisi a l'etape 1
    :param uuid_prix_choisi: uuid (str) du tarif LIBRE choisi a l'etape 2
    :param montant_libre_saisi: centimes (int) valides par le serializer, ou None
    :param uuids_des_ajouts: liste des uuid (str) des tarifs fixes appuyes, dans
        l'ordre. Un uuid qui n'est pas un tarif fixe du produit est ignore.
    :param valider_le_cumul: True quand le caissier appuie sur le cumul
    :return: dict pour le template (voir les cles en bas)
    """
    if uuids_des_ajouts is None:
        uuids_des_ajouts = []

    contexte_recharge = {
        "tag_id": carte.tag_id,
        "uuid_pv": str(point_de_vente.uuid) if point_de_vente else "",
        "produits": [],
        "produit_choisi": None,
        "tarifs": [],
        "tarif_choisi": None,
        # Le cumul des appuis sur « +1 », « +5 », « +10 » (etape 2)
        # / The sum of the "+1 / +5 / +10" taps (step 2)
        "ajouts_csv": "",
        "cumul_centimes": 0,
        "montant_a_saisir": False,
        "montant_centimes": None,
        # Les champs « repid- » du formulaire de l'etape 4 : un par tarif.
        # / The step 4 form "repid-" fields: one per price.
        "lignes_du_formulaire": [],
        "solde_apres_centimes": None,
        "moyens_paiement": [],
        # Cle d'idempotence du formulaire #card-recharge-form (hx_card_recharge.html).
        # Un double appui sur « Valider » ne recharge qu'une fois.
        # Voir _executer_avec_cle_idempotence().
        # / Idempotency key of #card-recharge-form: a double tap tops up once.
        "cle_idempotence_paiement": uuid_module.uuid4(),
    }

    # Sans point de vente connu, on ne propose pas de recharge.
    # / Without a known POS, no top-up is offered.
    if point_de_vente is None:
        return contexte_recharge

    # 1. Les produits de recharge du lieu (utilisables depuis tous les PV).
    # / 1. The venue top-up products (usable from every POS).
    produits_de_recharge = _produits_de_recharge_du_lieu()

    produit_choisi_en_base = None
    for produit in produits_de_recharge:
        if not produit.prix_euros:
            continue
        est_le_produit_choisi = str(produit.uuid) == uuid_produit_choisi
        if est_le_produit_choisi:
            produit_choisi_en_base = produit
        contexte_recharge["produits"].append(
            {
                "uuid": str(produit.uuid),
                # Le nom de la monnaie suffit : le titre de la zone dit deja « Recharger »
                # / The currency name is enough: the zone title already says "Top up"
                "nom": produit.asset.name,
                "icone": ICONES_RECHARGE.get(produit.methode_caisse, "coins"),
                "est_offert": produit.methode_caisse in METHODES_RECHARGE_GRATUITES,
                "est_choisi": est_le_produit_choisi,
            }
        )

    if produit_choisi_en_base is None:
        return contexte_recharge

    produit_est_offert = produit_choisi_en_base.methode_caisse in METHODES_RECHARGE_GRATUITES
    contexte_recharge["produit_choisi"] = {
        "uuid": str(produit_choisi_en_base.uuid),
        "nom": produit_choisi_en_base.asset.name,
        "est_offert": produit_est_offert,
    }

    # 2a. Les tarifs fixes du produit choisi, ranges par uuid, et le tarif libre choisi
    # / 2a. The chosen product's fixed prices by uuid, and the chosen free price
    tarifs_fixes_par_uuid = {}
    tarif_libre_choisi_en_base = None
    for tarif in produit_choisi_en_base.prix_euros:
        if tarif.free_price:
            if str(tarif.uuid) == uuid_prix_choisi:
                tarif_libre_choisi_en_base = tarif
        else:
            tarifs_fixes_par_uuid[str(tarif.uuid)] = tarif

    # 2b. Le cumul : on relit chaque appui. Un uuid inconnu est ignore.
    # / 2b. The sum: re-read every tap. An unknown uuid is ignored.
    uuids_des_ajouts_valides = []
    quantite_par_uuid_de_tarif = {}
    cumul_centimes = 0
    for uuid_de_l_ajout in uuids_des_ajouts:
        tarif_de_l_ajout = tarifs_fixes_par_uuid.get(uuid_de_l_ajout)
        if tarif_de_l_ajout is None:
            continue
        uuids_des_ajouts_valides.append(uuid_de_l_ajout)
        quantite_deja_comptee = quantite_par_uuid_de_tarif.get(uuid_de_l_ajout, 0)
        quantite_par_uuid_de_tarif[uuid_de_l_ajout] = quantite_deja_comptee + 1
        cumul_centimes += int(round(tarif_de_l_ajout.prix * 100))

    ajouts_csv = ",".join(uuids_des_ajouts_valides)
    contexte_recharge["ajouts_csv"] = ajouts_csv
    contexte_recharge["cumul_centimes"] = cumul_centimes

    # 2c. Les boutons de l'etape 2. Chaque bouton fixe connait la liste des appuis
    #     qu'il enverra : la liste actuelle, plus lui-meme.
    # / 2c. Step 2 buttons. Each fixed button knows the tap list it will send.
    for tarif in produit_choisi_en_base.prix_euros:
        if ajouts_csv:
            ajouts_apres_cet_appui = f"{ajouts_csv},{tarif.uuid}"
        else:
            ajouts_apres_cet_appui = str(tarif.uuid)
        contexte_recharge["tarifs"].append(
            {
                "uuid": str(tarif.uuid),
                "prix_euros": tarif.prix,
                "est_libre": tarif.free_price,
                "ajouts_apres_cet_appui": ajouts_apres_cet_appui,
            }
        )

    # 3. Le montant et les lignes de la vente :
    #    - le tarif libre choisi : une ligne, au montant saisi ;
    #    - le cumul valide : une ligne par tarif fixe appuye, avec sa quantite.
    # / 3. Amount and sale lines: free price (one line) or validated sum (one
    #   line per fixed price, with its quantity).
    articles_de_la_recharge = []
    if tarif_libre_choisi_en_base is not None:
        contexte_recharge["tarif_choisi"] = {
            "uuid": str(tarif_libre_choisi_en_base.uuid),
            "est_libre": True,
            "minimum_euros": tarif_libre_choisi_en_base.prix,
        }
        if montant_libre_saisi is None:
            contexte_recharge["montant_a_saisir"] = True
            return contexte_recharge
        montant_centimes = montant_libre_saisi
        contexte_recharge["lignes_du_formulaire"].append(
            {
                "uuid_du_tarif": str(tarif_libre_choisi_en_base.uuid),
                "quantite": 1,
                "montant_libre_centimes": montant_libre_saisi,
            }
        )
        articles_de_la_recharge.append(
            {"product": produit_choisi_en_base, "price": tarif_libre_choisi_en_base, "quantite": 1}
        )
    elif valider_le_cumul and cumul_centimes > 0:
        montant_centimes = cumul_centimes
        for uuid_du_tarif, quantite in quantite_par_uuid_de_tarif.items():
            contexte_recharge["lignes_du_formulaire"].append(
                {
                    "uuid_du_tarif": uuid_du_tarif,
                    "quantite": quantite,
                    "montant_libre_centimes": None,
                }
            )
            articles_de_la_recharge.append(
                {
                    "product": produit_choisi_en_base,
                    "price": tarifs_fixes_par_uuid[uuid_du_tarif],
                    "quantite": quantite,
                }
            )
    else:
        # Etape 2 : on affiche les boutons et le cumul en cours
        # / Step 2: show the buttons and the current sum
        return contexte_recharge

    contexte_recharge["montant_centimes"] = montant_centimes

    # 4. Le solde de CETTE monnaie apres la recharge (base locale, pas de Fedow distant)
    # / 4. The balance of THIS currency after the top-up (local DB, no remote Fedow)
    wallet_de_la_carte = _obtenir_ou_creer_wallet(carte)
    solde_actuel_centimes = WalletService.obtenir_solde(
        wallet_de_la_carte, produit_choisi_en_base.asset
    )
    contexte_recharge["solde_apres_centimes"] = solde_actuel_centimes + montant_centimes

    # Les moyens de paiement d'une recharge payante : ceux du point de vente,
    # sans le cashless (regle de _determiner_moyens_paiement pour RE).
    # / Payment methods for a paid top-up: the POS ones, without cashless.
    if not produit_est_offert:
        contexte_recharge["moyens_paiement"] = _determiner_moyens_paiement(
            point_de_vente, articles_de_la_recharge
        )

    return contexte_recharge


def _panier_contient_recharges(articles_panier):
    """
    Vérifie si le panier contient au moins un article de recharge (RE/RC/TM).
    Checks if the cart contains at least one top-up article (RE/RC/TM).

    LOCALISATION : laboutik/views.py

    :param articles_panier: liste de dicts retournée par _extraire_articles_du_panier()
    :return: True si au moins une recharge, False sinon
    """
    for article in articles_panier:
        if article["product"].methode_caisse in METHODES_RECHARGE:
            return True
    return False


def _panier_contient_recharges_payantes(articles_panier):
    """
    Vérifie si le panier contient des recharges euros (RE) qui nécessitent un paiement.
    Les recharges cadeau (RC) et temps (TM) sont gratuites et ne comptent pas.
    / Checks if the cart contains euro top-ups (RE) that require payment.
    Gift (RC) and time (TM) top-ups are free and don't count.

    LOCALISATION : laboutik/views.py

    :param articles_panier: liste de dicts retournée par _extraire_articles_du_panier()
    :return: True si au moins une recharge payante (RE), False sinon
    """
    for article in articles_panier:
        if article["product"].methode_caisse in METHODES_RECHARGE_PAYANTES:
            return True
    return False


def _tarif_est_en_points(tarif):
    """
    Le tarif est-il en points ou en temps ?
    / Is the price in points or time?

    LOCALISATION : laboutik/views.py

    Oui s'il porte une monnaie (`asset`, FID ou TIM) OU s'il est coche « non
    fiduciaire ». Un tarif coche sans monnaie n'est donc jamais pris pour un
    tarif en euros.
    / Yes if it carries a currency OR is marked non-fiduciary.

    :param tarif: Price
    :return: bool
    """
    return tarif.asset_id is not None or tarif.non_fiduciaire


def _panier_est_en_points(articles_panier):
    """
    Le panier contient-il au moins un tarif en points ou en temps ?
    / Does the cart hold at least one points or time price?

    LOCALISATION : laboutik/views.py

    Un tarif en points porte sa monnaie (`price.asset`, FID ou TIM). Un tarif en
    euros n'en porte pas.
    Ne leve jamais d'erreur : le melange de monnaies est refuse par
    _monnaie_du_panier(), appelee par les gardes de paiement.
    / Never raises: mixed currencies are refused by _monnaie_du_panier().

    :param articles_panier: liste de dicts de _extraire_articles_du_panier()
    :return: bool
    """
    for article in articles_panier:
        if _tarif_est_en_points(article["price"]):
            return True
    return False


def _monnaie_du_panier(articles_panier):
    """
    La monnaie non monetaire du panier, ou None pour un panier en euros.
    / The cart's non-monetary currency, or None for a euro cart.

    LOCALISATION : laboutik/views.py

    Un panier ne contient qu'une monnaie : uniquement des euros, OU uniquement
    UNE monnaie de points ou de temps. Additionner des points et des euros (ou
    des points et des heures) n'aurait pas de sens.

    Appelee par / Called by : moyens_paiement(), _executer_paiement().

    :param articles_panier: liste de dicts de _extraire_articles_du_panier()
    :return: Asset (FID ou TIM), ou None
    :raises ValueError: le panier melange plusieurs monnaies (message pour le caissier)
    """
    monnaies_du_panier = set()
    for article in articles_panier:
        monnaies_du_panier.add(article["price"].asset)

    if len(monnaies_du_panier) > 1:
        raise ValueError(
            _(
                "Un panier ne mélange pas plusieurs monnaies : "
                "encaissez-les séparément."
            )
        )
    if not monnaies_du_panier:
        return None
    return monnaies_du_panier.pop()


def _currency_data_du_panier(articles_panier):
    """
    L'unite des montants d'un ecran de paiement : l'euro, ou la monnaie de points
    ou de temps du panier (« 300,00 Points fidélité »).
    / The amount unit of a payment screen: euro, or the cart's points currency.

    LOCALISATION : laboutik/views.py

    Meme forme que CURRENCY_DATA : les gabarits lisent `currency_data.symbol`.
    Un panier melange (refuse par les gardes de paiement) garde l'euro.
    / Same shape as CURRENCY_DATA. A mixed cart (refused by the guards) keeps euro.

    :param articles_panier: liste de dicts de _extraire_articles_du_panier()
    :return: dict {"cc", "symbol", "name"}
    """
    try:
        monnaie_du_panier = _monnaie_du_panier(articles_panier)
    except ValueError:
        return CURRENCY_DATA
    if monnaie_du_panier is None:
        return CURRENCY_DATA
    return {
        "cc": monnaie_du_panier.currency_code,
        "symbol": monnaie_du_panier.name,
        "name": monnaie_du_panier.name,
    }


def _panier_peut_etre_offert(articles_panier, request):
    """
    Le panier peut-il etre offert (tuile et paiement OFFRIR) ?
    / Can the cart be gifted (GIFT tile and payment)?

    LOCALISATION : laboutik/views.py

    Oui si le responsable de la caisse est en mode gerant, LU EN BASE via la
    session (ResponsableCaisse.edit_mode), jamais une valeur envoyee par le
    navigateur.
    Non, meme en mode gerant, pour :
    - un retour de consigne : c'est un remboursement, pas une vente ;
    - une recharge en euros : offrir creerait de la monnaie locale remboursable ;
    - un panier en points ou en temps : il se paie uniquement par carte NFC.
    / Yes when the register's manager is in manager mode (read from the database
    through the session). Never for a deposit return, a euro top-up or a points cart.

    Appelee par / Called by : moyens_paiement(), _rendre_popup_paiement_client_identifie(),
    _executer_paiement() (garde serveur / server guard).

    :param articles_panier: liste de dicts de _extraire_articles_du_panier()
    :param request: la requete (le responsable est dans sa session)
    :return: bool
    """
    responsable = responsable_de_la_session(request)
    if not responsable.edit_mode:
        return False
    if _panier_contient_retour_consigne(articles_panier):
        return False
    if _panier_contient_recharges_payantes(articles_panier):
        return False
    if _panier_est_en_points(articles_panier):
        return False
    return True


def _panier_contient_retour_consigne(articles_panier):
    """
    Vérifie si le panier contient au moins un retour de consigne (CR).
    / Checks if the cart contains at least one deposit return (CR).

    LOCALISATION : laboutik/views.py

    Un retour de consigne rend de l'argent au client : son prix est NEGATIF.
    C'est la seule opération du comptoir qui va dans ce sens, et elle change le
    comportement de tout l'écran de paiement (moyens proposés, total en valeur
    absolue, libellés). D'où ce test, fait une fois et partagé.
    / A deposit return gives money back: its price is NEGATIVE. It changes the whole
      payment screen, hence this shared test.

    :param articles_panier: liste de dicts retournée par _extraire_articles_du_panier()
    :return: True si au moins un retour de consigne, False sinon
    """
    for article in articles_panier:
        if article["product"].methode_caisse == Product.RETOUR_CONSIGNE:
            return True
    return False


def _panier_est_uniquement_retour_consigne(articles_panier):
    """
    Vérifie que TOUS les articles du panier sont des retours de consigne.
    / Checks that EVERY article in the cart is a deposit return.

    LOCALISATION : laboutik/views.py

    Sert à refuser les paniers mélangés. Le total d'un panier qui porte une consigne
    est affiché en valeur absolue : sur un panier mélangé (une bière à 3 € et un
    retour à -1 €), le total vaut 2 € et l'écran annoncerait « à rembourser 2 € »
    alors que le client DOIT 2 €. La valeur absolue n'a de sens que si le panier est
    entièrement négatif.
    / Used to refuse mixed carts: abs() on the total only makes sense when the whole
      cart is negative.

    :param articles_panier: liste de dicts retournée par _extraire_articles_du_panier()
    :return: True si le panier est non vide et entièrement composé de retours (CR)
    """
    if not articles_panier:
        return False
    for article in articles_panier:
        if article["product"].methode_caisse != Product.RETOUR_CONSIGNE:
            return False
    return True


def _asset_de_retour_consigne(articles_panier):
    """
    Détermine la monnaie à créditer pour un panier de retours de consigne.
    / Determines the currency to credit for a cart of deposit returns.

    LOCALISATION : laboutik/views.py

    Un seul endroit décide, et deux appelants s'en servent : l'écran qui propose (ou
    non) le bouton CASHLESS, et le paiement qui refuse. Les séparer les ferait diverger,
    et le caissier verrait un bouton menant à un refus certain.
    / One place decides, two callers use it: the screen that offers the CASHLESS button
      and the payment that refuses. Splitting them would let them drift apart.

    Trois raisons de ne pas pouvoir créditer :
    - le produit ne désigne aucune monnaie (`Product.asset` vide) ;
    - cette monnaie n'est pas locale : un asset cadeau rendrait au client une monnaie
      offerte par le lieu, à la place de la somme qu'il avait avancée ;
    - le panier porte plusieurs monnaies : le crédit vise un seul asset pour le total.

    :param articles_panier: liste de dicts, tous des retours de consigne
    :return: tuple (asset ou None, message d'erreur traduit ou None)
    """
    if not articles_panier:
        return None, _("Panier vide.")

    asset_a_crediter = articles_panier[0]["product"].asset

    if asset_a_crediter is None:
        return None, _(
            "Ce retour de consigne n'a pas de monnaie associée. Prévenez le gestionnaire."
        )

    if asset_a_crediter.category != Asset.TLF:
        return None, _("Un retour de consigne se rembourse en monnaie locale.")

    for article in articles_panier:
        if article["product"].asset_id != asset_a_crediter.uuid:
            return None, _(
                "Ces retours de consigne portent sur des monnaies différentes. "
                "Rendez-les séparément."
            )

    return asset_a_crediter, None


def _tarifs_en_euros_vendables_a_la_caisse(produit):
    """
    Les tarifs EN EUROS d'un produit que la caisse sait vendre, dans l'ordre de la
    caisse (`_tarifs_vendables_a_la_caisse`). Sans les tarifs en points ou en temps.
    / The EURO prices of a product the POS can sell, in POS order.

    LOCALISATION : laboutik/views.py

    Le prix d'un retour de consigne est le premier de ces tarifs, pris sur le gobelet
    relié. L'admin des produits de caisse refuse un retour relié à un gobelet qui n'en a
    aucun : la caisse et l'admin lisent donc la même règle, ici.
    / A deposit return's price is the first of these prices, on the linked cup. The POS
    product admin refuses a return linked to a cup without any: one shared rule.

    Appelée par / Called by : _prix_de_la_consigne_remboursee_en_centimes(),
    Administration/admin/products.py POSProductForm.clean().

    :param produit: Product
    :return: QuerySet de Price
    """
    return _tarifs_vendables_a_la_caisse().filter(
        product=produit,
        asset__isnull=True,
        non_fiduciaire=False,
    )


def _prix_de_la_consigne_remboursee_en_centimes(produit_de_retour):
    """
    Le prix d'un retour de consigne, en centimes, NÉGATIF : l'opposé du prix du produit
    consigne qu'il rembourse (`Product.consigne_remboursee`, le gobelet vendu).
    / The price of a deposit return, in cents, NEGATIVE: minus the sold cup's price.

    LOCALISATION : laboutik/views.py

    Le prix propre du produit « Retour de consigne » n'est jamais utilisé (D11) : la
    tuile, le total de la caisse, les espèces rendues et le recrédit de la carte
    prennent tous le prix du gobelet. Le retour
    annule ainsi exactement la vente du gobelet.
    Le prix du gobelet est son premier tarif en euros vendable à la caisse, lu comme la
    tuile du gobelet le lit (`_tarifs_vendables_a_la_caisse`, les euros d'abord).
    / The return product's own price is never used: tile, total, cash and card
    re-credit all take the cup's price (its first POS-sellable euro price).

    Appelée par / Called by : _construire_donnees_articles() (tuile),
    _extraire_articles_du_panier() (prix du panier, calculé par le serveur).

    :param produit_de_retour: Product de méthode de caisse RETOUR_CONSIGNE
    :return: int, centimes, négatif
    :raises ValueError: aucune consigne reliée, ou consigne sans tarif en euros
        (message traduit, lisible par le caissier)
    """
    produit_de_la_consigne = produit_de_retour.consigne_remboursee
    if produit_de_la_consigne is None:
        raise ValueError(
            _(
                "Le retour « %(nom)s » ne dit pas quelle consigne il rembourse. "
                "Prévenez le gestionnaire : il faut le relier au produit consigne "
                "dans l'administration."
            )
            % {"nom": produit_de_retour.name}
        )

    tarif_en_euros_de_la_consigne = _tarifs_en_euros_vendables_a_la_caisse(
        produit_de_la_consigne
    ).first()
    if tarif_en_euros_de_la_consigne is None:
        raise ValueError(
            _(
                "La consigne « %(nom)s » n'a pas de tarif en euros : "
                "le retour ne peut pas être remboursé. Prévenez le gestionnaire."
            )
            % {"nom": produit_de_la_consigne.name}
        )

    # Conversion euros → centimes par Decimal, arrondie au demi supérieur : le prix
    # est déjà au centime, l'arrondi ne fait que produire un entier exact.
    # / Euros → cents through Decimal; the price is already whole cents.
    prix_de_la_consigne_en_centimes = int(
        (Decimal(tarif_en_euros_de_la_consigne.prix) * 100).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
    return -prix_de_la_consigne_en_centimes


def _panier_contient_uniquement_recharges_gratuites(articles_panier):
    """
    Vérifie si le panier ne contient QUE des recharges gratuites (RC/TM).
    Pas de ventes normales, pas de recharges euros, pas d'adhesions, pas de billets.
    / Checks if the cart contains ONLY free top-ups (RC/TM).
    No normal sales, no euro top-ups, no memberships, no tickets.

    LOCALISATION : laboutik/views.py

    :param articles_panier: liste de dicts retournée par _extraire_articles_du_panier()
    :return: True si uniquement RC/TM, False sinon
    """
    if not articles_panier:
        return False
    for article in articles_panier:
        if article["product"].methode_caisse not in METHODES_RECHARGE_GRATUITES:
            return False
    return True

def _adhesions_actives_de_la_carte(carte):
    """
    Renvoie les adhesions actives du titulaire d'une carte cashless.
    / Returns the active memberships of a cashless card holder.

    LOCALISATION : laboutik/views.py

    Une carte anonyme (sans utilisateur) n'a aucune adhesion : liste vide.
    Le tri final (adhesion valide ou non) est fait par Membership.is_valid().

    APPELEE PAR :
    - PaiementViewSet.retour_carte() : popup « Verifier une carte »
    - _adhesions_a_afficher_apres_paiement() : ecran de succes d'un paiement cashless

    :param carte: CarteCashless (seul carte.user est lu)
    :return: liste de Membership valides (price__product deja charge)
    """
    adhesions_actives = []

    carte_sans_titulaire = carte.user is None
    if carte_sans_titulaire:
        return adhesions_actives

    # CANCELED n'est PAS exclu ici : une adhesion resiliee court
    # jusqu'a sa deadline (l'adherent a paye sa periode), et c'est
    # is_valid() qui tranche. L'exclure au niveau SQL priverait
    # l'adherent de son adhesion des la resiliation.
    # ADMIN_CANCELED reste exclu : annulation administrative, effet
    # immediat, avoir possible.
    # / CANCELED is NOT excluded here: a cancelled membership runs
    # until its deadline and is_valid() decides. ADMIN_CANCELED stays
    # excluded: admin cancellation is immediate.
    adhesions_du_titulaire = (
        Membership.objects.filter(
            user=carte.user,
        )
        .exclude(
            status=Membership.ADMIN_CANCELED,
        )
        .select_related("price__product")
    )
    for adhesion in adhesions_du_titulaire:
        if adhesion.is_valid():
            adhesions_actives.append(adhesion)
    return adhesions_actives


def _adhesions_a_afficher_apres_paiement(carte):
    """
    Renvoie les adhesions a montrer sur l'ecran de succes d'un paiement cashless.
    / Returns the memberships to show on the cashless payment success screen.

    LOCALISATION : laboutik/views.py

    L'affichage depend du reglage « Afficher les adhesions au retour d'un paiement »
    (LaboutikConfiguration.show_membership_after_payment, admin laboutik).
    Reglage desactive : liste vide, et aucune requete sur les adhesions.

    FLUX : PaiementViewSet._payer_par_nfc() -> CETTE FONCTION
    -> context["adhesions_actives"] -> hx_return_payment_success.html

    :param carte: CarteCashless qui vient de payer
    :return: liste de Membership valides, ou liste vide
    """
    configuration_laboutik = LaboutikConfiguration.get_solo()
    affichage_des_adhesions_active = configuration_laboutik.show_membership_after_payment
    if not affichage_des_adhesions_active:
        return []
    return _adhesions_actives_de_la_carte(carte)


def _somme_encaissee_du_panier_en_centimes(articles_panier):
    """
    La somme d'argent que le caissier encaisse pour ce panier (espèces, CB, chèque),
    en centimes, signée : négative pour un retour de consigne (argent rendu).
    / The money the cashier collects for this cart, in cents, signed.

    LOCALISATION : laboutik/views.py

    C'est la somme demandée au client (le total du panier) SANS les recharges cadeau :
    elles sont offertes par le lieu, et le service de vente leur écrit un règlement
    « offert » (FREE). Un panier qui mêle une recharge cadeau à d'autres articles est
    refusé avant d'arriver ici (`_panier_melange_recharge_cadeau_et_autres_articles`).
    Elle devient le montant du règlement espèces / CB / chèque de la vente : un montant
    copié de ce qui est encaissé, pas une somme des lignes écrites.
    / The total asked from the customer, without gift top-ups (offered, FREE payment).

    :param articles_panier: liste de dicts de _extraire_articles_du_panier()
    :return: int
    """
    somme_encaissee_en_centimes = 0
    for article in articles_panier:
        article_est_une_recharge_cadeau = (
            article["product"].methode_caisse in METHODES_RECHARGE_GRATUITES
        )
        if article_est_une_recharge_cadeau:
            continue
        somme_encaissee_en_centimes += article["prix_centimes"] * article["quantite"]
    return somme_encaissee_en_centimes


def _moyens_d_une_part(moyens_paiement):
    """
    Les moyens de paiement qu'une part d'une addition partagee peut utiliser ici.
    / The payment methods a part of a shared bill can use here.

    LOCALISATION : laboutik/views.py

    Ceux de services_addition_partagee.MOYENS_D_UNE_PART (especes, CB, cheque) que
    le point de vente propose, dans cet ordre.

    :param moyens_paiement: liste des codes proposes (_determiner_moyens_paiement)
    :return: liste de codes (ex : ["espece", "carte_bancaire"])
    """
    moyens_de_la_part = []
    for code_du_moyen in MOYENS_D_UNE_PART:
        if code_du_moyen in moyens_paiement:
            moyens_de_la_part.append(code_du_moyen)
    return moyens_de_la_part


def _raison_du_refus_du_partage(articles_panier, moyens_paiement):
    """
    Dit pourquoi ce panier ne peut pas etre partage, ou None s'il le peut.
    / Tells why this cart cannot be shared, or None if it can.

    LOCALISATION : laboutik/views.py

    Un partage fait de l'addition une vente payee en plusieurs fois, plus tard, sans
    la carte du client. On refuse donc :
    - un panier vide ou gratuit : il n'y a rien a partager ;
    - un retour de consigne : on rend de l'argent ;
    - un panier en points ou en temps : il se paie par la carte du client ;
    - une recharge : elle est payee par un seul moyen ;
    - ce qui ne passe pas par une addition (prix libre, poids, adhesion, billet) :
      services_table.raison_du_refus_d_un_article_de_table ;
    - un point de vente sans especes, CB ni cheque.
    La tuile « Partager » ne s'affiche que si cette fonction renvoie None.
    / Refused: empty or free cart, deposit return, points cart, top-up, articles that
    cannot go on a bill, no cash/card/cheque method.

    Appelee par / Called by : moyens_paiement(), PartageViewSet

    :param articles_panier: liste de dicts au format du panier
    :param moyens_paiement: liste des codes proposes (_determiner_moyens_paiement)
    :return: message (str), ou None
    """
    if not articles_panier:
        return _("Panier vide.")
    if _calculer_total_panier_centimes(articles_panier) == 0:
        return _("Ce panier est gratuit : il n'y a rien à partager.")
    if _panier_contient_retour_consigne(articles_panier):
        return _("Un retour de consigne ne se partage pas.")
    if _panier_est_en_points(articles_panier):
        return _("Un panier en points ou en temps ne se partage pas.")
    if _panier_contient_recharges(articles_panier):
        return _("Une recharge ne se partage pas.")
    for article_du_panier in articles_panier:
        raison_du_refus = raison_du_refus_d_un_article_de_table(article_du_panier)
        if raison_du_refus is not None:
            return raison_du_refus
    if not _moyens_d_une_part(moyens_paiement):
        return _("Ce point de vente n'accepte ni espèces, ni CB, ni chèque.")
    return None


def _operateur_de_la_caisse(request):
    """
    La personne qui encaisse, enregistrée comme opérateur (vente, clôture, sortie
    de caisse, fond de caisse, correction, commande) : le compte du responsable de
    caisse de la session. La permission HasResponsableCaisseEnSession garantit
    qu'il y en a un.
    / Who collects the money: the session manager's account.

    LOCALISATION : laboutik/views.py

    :param request: la requête
    :return: TibilletUser
    """
    return responsable_de_la_session(request).user


def _panier_melange_recharge_cadeau_et_autres_articles(articles_panier):
    """
    Le panier contient-il une recharge cadeau (RC) ET au moins un autre article ?
    / Does the cart hold a gift top-up (RC) AND at least one other item?

    LOCALISATION : laboutik/views.py

    Un tel panier est refusé par le serveur : la caisse additionne tous les articles
    pour calculer la somme à payer, cadeau compris, et le client paierait le cadeau. La recharge cadeau se fait à part ; seule,
    elle est créditée sans paiement (`identifier_client`).
    / Such a cart is refused: the register would make the customer pay for the gift.

    Appelée par / Called by : _executer_paiement(), _executer_paiement_complementaire().

    :param articles_panier: liste de dicts de _extraire_articles_du_panier()
    :return: bool
    """
    panier_contient_une_recharge_cadeau = False
    panier_contient_un_autre_article = False
    for article in articles_panier:
        if article["product"].methode_caisse in METHODES_RECHARGE_GRATUITES:
            panier_contient_une_recharge_cadeau = True
        else:
            panier_contient_un_autre_article = True
    return panier_contient_une_recharge_cadeau and panier_contient_un_autre_article


# --------------------------------------------------------------------------- #
#  CaisseViewSet — pages principales                                          #
# --------------------------------------------------------------------------- #

def _renvoyer_vers_l_ecran_d_ouverture_si_caisse_fermee(viewset, exc):
    """
    Caisse pas encore ouverte : renvoie vers l'écran d'ouverture, sinon None.
    / Register not opened yet: sends back to the opening screen, else None.

    LOCALISATION : laboutik/views.py

    Appelée par le `handle_exception` des ViewSets de la caisse qui demandent un
    responsable : Caisse, Paiement, Partage, VentesEnPause, Commande, ArticlePanel,
    ModeEdition. Un ViewSet qui exige HasResponsableCaisseEnSession sans ce
    `handle_exception` laisse ses boutons muets (test :
    test_caisse_responsable_ouverture.py). Quand la permission HasResponsableCaisseEnSession
    refuse (aucun responsable dans la session, admin du lieu compris), un 403 JSON
    ne s'afficherait pas : htmx ne remplace rien sur un 403, le bouton ne ferait
    rien. Cas réel : le déploiement en plein service, ou un responsable supprimé.
    On renvoie donc vers l'écran d'ouverture : HX-Redirect pour une requête htmx,
    redirection classique sinon. `type_app` est gardé : sans lui, l'application
    Android ne charge pas cordova.js, et le lecteur NFC ne marche pas.
    / htmx swaps nothing on a 403: redirect to the opening screen instead, keeping
      type_app (needed by the Android app to load cordova.js).

    :param viewset: le ViewSet qui a levé l'exception
    :param exc: l'exception
    :return: HttpResponse ou None
    """
    acces_refuse = isinstance(
        exc, (exceptions_drf.PermissionDenied, exceptions_drf.NotAuthenticated)
    )
    if not acces_refuse:
        return None
    # Les actions de l'écran d'ouverture ne demandent pas de responsable : un refus
    # y vient du contrôle du terminal. Il garde sa réponse habituelle.
    # / Opening-screen actions need no manager: a refusal there keeps its response.
    if viewset.action in ACTIONS_DE_L_ECRAN_D_OUVERTURE:
        return None

    requete = viewset.request
    # Pas connecté du tout : ce n'est pas une caisse fermée, c'est un refus (403).
    # / Not logged in at all: a plain refusal (403).
    if not requete.user or not requete.user.is_authenticated:
        return None
    if responsable_de_la_session(requete) is not None:
        return None

    type_app = requete.GET.get("type_app") or requete.POST.get("type_app") or "unknown"
    url_de_l_ecran_d_ouverture = (
        f"{reverse('laboutik-caisse-list')}?{urlencode({'type_app': type_app})}"
    )
    if requete.htmx:
        return HttpResponseClientRedirect(url_de_l_ecran_d_ouverture)
    return HttpResponseRedirect(url_de_l_ecran_d_ouverture)


# Liens affichés quand l'accès à la caisse est refusé (voir CaisseViewSet.handle_exception)
# / Links shown when POS access is denied (see CaisseViewSet.handle_exception)
URL_DE_TELECHARGEMENT_APPLICATION_ANDROID = "https://nuage.codecommun.coop/s/SdcdkDcWYRPETpf"
URL_DOCUMENTATION_APPLICATION_ANDROID = (
    "https://doc.tibillet.coop/docs/installer-lapplication-laboutik"
)


class CaisseViewSet(viewsets.ViewSet):
    """
    Pages principales de la caisse LaBoutik.
    Main pages of the LaBoutik cash register.

    - list()            → page d'attente carte primaire / primary card waiting page
    - carte_primaire()  → validation carte NFC + redirection / NFC card validation + redirect
    - point_de_vente()  → interface POS (service direct, tables, kiosk) / POS interface
    """

    # HasLaBoutikTerminalAccess : terminal appairé ou admin du lieu.
    # HasResponsableCaisseEnSession : un responsable a ouvert la caisse (laboutik/permissions.py).
    # / Paired terminal or venue admin, then: a manager opened the register.
    permission_classes = [HasLaBoutikTerminalAccess, HasResponsableCaisseEnSession]

    def handle_exception(self, exc):
        """
        Remplace le refus JSON de la page d'accueil de la caisse par une page HTML.
        / Replaces the JSON refusal of the POS home page with an HTML page.

        LOCALISATION : laboutik/views.py

        Quand GET /laboutik/caisse/ est refusé (pas de terminal appairé, pas d'admin
        du lieu, pas de clé API, lieu legacy ou module caisse éteint), DRF renverrait
        un JSON du type {"detail": "..."}. Un humain qui tombe sur cette page a besoin
        de l'application. On lui montre donc un QR code pour la télécharger,
        un lien cliquable et le lien vers la documentation.

        Seule l'action `list` est concernée. Les autres routes de la caisse
        (HTMX, POST, exports) gardent la réponse DRF habituelle.
        / Only `list` is affected. Other POS routes keep the usual DRF response.
        """
        reponse_caisse_fermee = _renvoyer_vers_l_ecran_d_ouverture_si_caisse_fermee(
            self, exc
        )
        if reponse_caisse_fermee is not None:
            return reponse_caisse_fermee

        acces_refuse = isinstance(
            exc, (exceptions_drf.PermissionDenied, exceptions_drf.NotAuthenticated)
        )
        if acces_refuse and self.action == "list":
            # Le QR code est généré côté serveur, en SVG intégré à la page :
            # environ 1,5 Ko, et la page marche même sans JavaScript.
            # / Server-side inline SVG QR code: ~1.5 KB, works without JavaScript.
            qrcode_du_telechargement = segno.make(
                URL_DE_TELECHARGEMENT_APPLICATION_ANDROID, micro=False
            )
            qrcode_svg = qrcode_du_telechargement.svg_inline(scale=6, light="white")

            contexte = {
                "qrcode_svg": qrcode_svg,
                "url_de_telechargement": URL_DE_TELECHARGEMENT_APPLICATION_ANDROID,
                "url_de_la_documentation": URL_DOCUMENTATION_APPLICATION_ANDROID,
            }
            return render(
                self.request,
                "laboutik/views/telecharger_application.html",
                contexte,
                status=403,
            )

        return super().handle_exception(exc)

    def list(self, request):
        """
        GET /laboutik/caisse/
        Écran d'ouverture de la caisse : carte primaire, ou choix dans la liste des
        responsables (si LaboutikConfiguration.ouverture_sans_carte).
        / Register opening screen: primary card, or pick in the managers list.

        Arriver sur cet écran FERME la session de caisse : le responsable précédent
        est oublié. C'est le geste « changer de responsable ».
        / Reaching this screen CLOSES the register session.
        """
        fermer_la_session_de_caisse(request)

        # pour le chargement des assets de cordova (plugins)
        type_app = request.GET.get("type_app", "unknown")

        state = _construire_state(user=request.user)
        context = {
            "state": state,
            "stateJson": dumps(state),
            "method": request.method,
            "type_app": type_app,
            "ouverture_sans_carte": LaboutikConfiguration.get_solo().ouverture_sans_carte,
        }
        return render(request, "laboutik/views/ask_primary_card.html", context)

    def _ouvrir_et_rediriger_vers_le_premier_point_de_vente(
        self, request, responsable, methode_d_ouverture, type_app
    ):
        """
        Pose la session de caisse, puis redirige vers le premier point de vente
        visible du responsable (tri par poid_liste). Sans point de vente : message.
        / Opens the register session, then redirects to the manager's first POS.

        LOCALISATION : laboutik/views.py

        Commun aux deux ouvertures : carte_primaire() et ouvrir_par_responsable().
        Comportement original de LaBoutik : pas de page de choix intermédiaire.
        L'URL ne porte AUCUN identifiant de carte : le responsable est dans la session.
        / Shared by both openings. The URL carries no card identifier.

        :param methode_d_ouverture: "carte" ou "liste" (pour le journal)
        :param type_app: "cordova" / "pi" / "desktop" / "unknown"
        """
        premier_point_de_vente = (
            responsable.points_de_vente.filter(hidden=False)
            .order_by("poid_liste")
            .first()
        )
        if premier_point_de_vente is None:
            logger.debug("ouverture de caisse : aucun PV configuré pour ce responsable")
            return render(
                request,
                "laboutik/partial/hx_primary_card_message.html",
                {
                    "msg": _("Aucun point de vente configuré"),
                },
            )

        ouvrir_la_session_de_caisse(request, responsable)

        logger.info(
            f"Caisse ouverte : responsable {uuid_court(responsable.uuid)}, "
            f"méthode {methode_d_ouverture}, compte connecté {uuid_court(request.user.pk)}"
        )

        parametres_de_l_url = urlencode(
            {"uuid_pv": premier_point_de_vente.uuid, "type_app": type_app}
        )
        url_point_de_vente = reverse("laboutik-caisse-point_de_vente")
        return HttpResponseClientRedirect(f"{url_point_de_vente}?{parametres_de_l_url}")

    @action(
        detail=False,
        methods=["post"],
        url_path="carte_primaire",
        url_name="carte_primaire",
    )
    def carte_primaire(self, request):
        """
        POST /laboutik/caisse/carte_primaire/
        Reçoit le tag NFC scanné, trouve le responsable de caisse, et ouvre la caisse.
        Receives the scanned NFC tag, finds the register manager, opens the register.

        - Carte inconnue → "Carte inconnue" / unknown card
        - Ancienne carte primaire (table CartePrimaire) sans responsable →
          "Carte primaire mais non liée à un responsable…"
        - Carte sans compte, ou compte sans responsable → "Carte non primaire"
        - L'ancien Fedow ne confirme pas la carte → ouverture refusée
          (voir _verifier_carte_primaire_aupres_de_l_ancien_fedow)
          / old Fedow does not confirm the card → opening refused
        - 0 PV visible → "Aucun point de vente configuré" / no visible POS configured
        - Sinon → session posée, redirection vers le premier PV (tri par poid_liste)
        """
        # Valider le tag NFC avec le serializer DRF (règle stack-ccc)
        # Validate the NFC tag with DRF serializer (stack-ccc rule)
        serializer = CartePrimaireSerializer(data=request.data)
        if not serializer.is_valid():
            # Extraire le premier message d'erreur pour l'affichage
            # Extract the first error message for display
            premiere_erreur = next(iter(serializer.errors.values()))[0]
            return render(
                request,
                "laboutik/partial/hx_primary_card_message.html",
                {
                    "msg": str(premiere_erreur),
                },
            )

        tag_id_de_la_carte_posee = serializer.validated_data["tag_id"]
        logger.debug(f"carte_primaire: tag_id reçu = {carte_courte(tag_id_de_la_carte_posee)}")

        # TODO: à faire valider par le "serializer" ?
        # "cordova" / "pi" / "desktop"
        type_app = request.POST.get("type_app", "unknown").strip()

        # Une carte inconnue en local est demandée à l'ancien Fedow, puis rapatriée.
        # C'est fait ICI, hors de tout bloc atomic : _trouver_le_responsable_de_la_carte
        # reste une lecture locale pure.
        # / A card unknown locally is fetched from the old Fedow, outside any atomic
        # block: _trouver_le_responsable_de_la_carte stays a pure local read.
        try:
            trouver_ou_rapatrier_la_carte(tag_id_de_la_carte_posee)
        except CarteCashless.DoesNotExist:
            # _trouver_le_responsable_de_la_carte répond « Carte inconnue » juste en dessous.
            # / _trouver_le_responsable_de_la_carte answers "Unknown card" just below.
            pass
        except (FedowInjoignable, CarteDUnLieuNonMigre) as refus_de_la_carte:
            return render(
                request,
                "laboutik/partial/hx_primary_card_message.html",
                {
                    "msg": refus_de_la_carte.message_pour_l_ecran,
                },
            )

        # Carte -> compte -> responsable de caisse
        # / Card -> account -> register manager
        responsable, carte_posee, erreur = _trouver_le_responsable_de_la_carte(
            tag_id_de_la_carte_posee
        )
        if erreur is not None:
            logger.debug(f"carte_primaire: {erreur}")
            return render(
                request,
                "laboutik/partial/hx_primary_card_message.html",
                {
                    "msg": erreur,
                },
            )

        # L'ancien Fedow fait autorité : il confirme que la carte est encore primaire
        # pour ce lieu. Sinon la caisse ne s'ouvre pas par cette carte.
        # / The old Fedow is authoritative: it confirms the card is still primary here.
        erreur_de_l_ancien_fedow = _verifier_carte_primaire_aupres_de_l_ancien_fedow(
            carte_posee
        )
        if erreur_de_l_ancien_fedow is not None:
            return render(
                request,
                "laboutik/partial/hx_primary_card_message.html",
                {
                    "msg": erreur_de_l_ancien_fedow,
                },
            )

        return self._ouvrir_et_rediriger_vers_le_premier_point_de_vente(
            request, responsable, "carte", type_app
        )

    @action(
        detail=False,
        methods=["get"],
        url_path="liste_responsables",
        url_name="liste_responsables",
    )
    def liste_responsables(self, request):
        """
        GET /laboutik/caisse/liste_responsables/
        Partiel de l'écran d'ouverture : un bouton par responsable de caisse.
        / Opening screen partial: one button per register manager.

        Refusé si l'ouverture sans carte est décochée dans la configuration.
        / Refused when opening without a card is disabled.
        """
        if not LaboutikConfiguration.get_solo().ouverture_sans_carte:
            raise PermissionDenied(_("Ouverture sans carte désactivée"))

        context = {
            "responsables": responsables_choisissables_dans_la_liste(),
            "type_app": request.GET.get("type_app", "unknown"),
        }
        return render(request, "laboutik/partial/hx_liste_responsables.html", context)

    @action(
        detail=False,
        methods=["post"],
        url_path="ouvrir_par_responsable",
        url_name="ouvrir_par_responsable",
    )
    def ouvrir_par_responsable(self, request):
        """
        POST /laboutik/caisse/ouvrir_par_responsable/
        Ouvre la caisse pour le responsable choisi dans la liste, sans carte.
        / Opens the register for the manager picked in the list, without a card.

        Le serveur refuse si l'ouverture sans carte est décochée : cacher le bouton
        ne suffit pas, un POST forcé passerait.
        Pas d'appel à l'ancien Fedow : aucune carte n'est posée.
        / Refused when disabled: hiding the button is not enough.
        """
        if not LaboutikConfiguration.get_solo().ouverture_sans_carte:
            raise PermissionDenied(_("Ouverture sans carte désactivée"))

        serializer = OuvertureParResponsableSerializer(data=request.data)
        if not serializer.is_valid():
            premiere_erreur = next(iter(serializer.errors.values()))[0]
            return render(
                request,
                "laboutik/partial/hx_primary_card_message.html",
                {
                    "msg": str(premiere_erreur),
                },
            )

        # Même règle que la liste : un responsable que la liste cache (carte NFC
        # uniquement, mode recharge) est introuvable ici, même par un POST forcé.
        # / Same rule as the list, even for a forced POST.
        responsable = (
            responsables_choisissables_dans_la_liste()
            .filter(uuid=serializer.validated_data["responsable_uuid"])
            .first()
        )
        if responsable is None:
            return render(
                request,
                "laboutik/partial/hx_primary_card_message.html",
                {
                    "msg": _("Responsable de caisse introuvable"),
                },
            )

        # La carte du responsable doit pouvoir signer les débits FED et les
        # vidages sur l'ancien Fedow (voir _tag_de_la_carte_qui_signe).
        # / The manager's card must be able to sign on the old Fedow.
        _declarer_la_carte_du_responsable_sans_bloquer(responsable)

        type_app = serializer.validated_data["type_app"]
        return self._ouvrir_et_rediriger_vers_le_premier_point_de_vente(
            request, responsable, "liste", type_app
        )

    @action(
        detail=False,
        methods=["get"],
        url_path="point_de_vente",
        url_name="point_de_vente",
    )
    def point_de_vente(self, request):
        """
        GET /laboutik/caisse/point_de_vente/
        Affiche l'interface POS selon le mode du point de vente.
        Displays the POS interface depending on the point of sale mode.

        Modes possibles / Possible modes :
        - Service direct → interface de vente immédiate / immediate sales interface
        - Tables (restaurant) → choix de table puis commande / table selection then order
        - Kiosk → interface borne libre-service / self-service kiosk interface
        """
        uuid_pv = request.GET.get("uuid_pv")
        type_app = request.GET.get("type_app", "unknown")

        # Récupérer l'UUID de table (mode restaurant uniquement)
        # Get the table UUID (restaurant mode only)
        id_table = request.GET.get("id_table") or None

        # --- Charger le point de vente depuis la DB ---
        # --- Load the point of sale from DB ---
        try:
            pv = PointDeVente.objects.get(uuid=uuid_pv)
        except (PointDeVente.DoesNotExist, ValueError):
            raise Http404(_("Point de vente introuvable"))

        # --- Vérifier que le responsable de la caisse a accès au PV ---
        # --- Check that the register's manager has access to the PV ---
        _valider_acces_au_point_de_vente(request, uuid_pv)

        # --- Le responsable de caisse (opérateur), lu dans la session ---
        # --- The register manager (operator), read from the session ---
        responsable = responsable_de_la_session(request)

        # --- Pré-charger les events billetterie en 3 requêtes max ---
        # --- Pre-load billetterie events in max 3 queries ---
        events_billetterie = None
        if pv.comportement == PointDeVente.BILLETTERIE:
            events_billetterie = _charger_events_billetterie()

        # --- Construire les données articles et catégories ---
        # --- Build article and category data ---
        # Les tuiles de recharge ne s'affichent que pour un responsable en
        # « mode recharge » (même règle que le serveur).
        # / Top-up tiles only show for a manager in top-up mode (same rule as the server).
        le_responsable_peut_recharger = _le_responsable_peut_recharger(request)
        articles = _construire_donnees_articles(
            pv,
            events_billetterie=events_billetterie,
            afficher_les_recharges=le_responsable_peut_recharger,
        )
        # Les boutons de categorie viennent des articles affiches.
        # / Category buttons come from the displayed articles.
        categories = _construire_donnees_categories(
            pv, articles, events_billetterie=events_billetterie
        )
        # Mode gérant : TVA et compte comptable de chaque tuile, affichés en mode
        # édition. / Manager mode: VAT and account of each tile, shown in edit mode.
        if responsable.edit_mode:
            _ajouter_la_tva_et_le_compte_aux_tuiles(articles)

        # --- Construire le state (enrichi avec PV + responsable) ---
        # --- Build state (enriched with POS + manager) ---
        state = _construire_state(pv, responsable, user=request.user)

        # --- Un seul ecran de vente pour tous les modes ---
        # Le gabarit lit pv.service_direct : en mode restaurant, il ajoute la
        # grille des tables et son CSS. Seul le titre change ici.
        # / One sales screen for every mode: the template reads pv.service_direct.
        template_name = "laboutik/views/common_user_interface.html"
        titre_page = _("Resto")
        if pv.service_direct:
            titre_page = _("Service direct")

        # Une table est choisie → l'ecran restaurant reste, sans la grille, avec
        # le bandeau de la table en tete du ticket (partial/_addition_de_table.html).
        # Table inconnue ou archivee → on revient a la grille des tables.
        # / A table is chosen → restaurant screen without the grid, with the table
        # banner on top of the ticket. Unknown table → back to the grid.
        nom_table = ""
        addition_de_table = None
        if id_table is not None:
            try:
                table_obj = Table.objects.get(uuid=id_table, archive=False)
            except (Table.DoesNotExist, ValueError, DjangoValidationError):
                table_obj = None
            if table_obj is None:
                id_table = None
            else:
                nom_table = table_obj.name
                addition_de_table = resume_de_l_addition(table_obj)
                titre_page = _("Commande table ") + nom_table

        # --- Vente en pause reprise depuis l'ecran Ventes (?reprendre=<uuid>) ---
        # VentesEnPauseViewSet.reprendre redirige ici sans rien supprimer. La vente en
        # pause est lue ICI, ses lignes preparees pour le panier
        # (partial/_reprendre_la_vente.html), puis ses lignes et elle sont effacees
        # (services_ventes_en_pause.py) : elle redevient un panier ordinaire. Une page GET qui supprime : c'est voulu. La vente reste
        # en base tant que la caisse n'est pas servie, et un rechargement de la page ne
        # trouve plus rien (le panier ne se remplit pas deux fois).
        # Seulement une vente en pause de CE point de vente.
        # / Resumed paused sale: read here, then deleted. A reload finds nothing.
        # La lecture et la suppression se font sous verrou : deux caisses qui
        # reprennent la meme vente, une seule recoit ses lignes. L'autre affiche
        # « deja reprise » (deja_reprise=True).
        # / Read and delete under lock: only one terminal gets the lines.
        vente_a_reprendre = None
        uuid_de_la_vente_a_reprendre = request.GET.get("reprendre", "")
        if uuid_de_la_vente_a_reprendre:
            try:
                resultat_de_la_reprise = reprendre_la_vente_en_pause(
                    uuid_de_la_vente_a_reprendre, pv, _tarifs_vendables_a_la_caisse()
                )
            except (ValueError, DjangoValidationError):
                resultat_de_la_reprise = None
            if resultat_de_la_reprise is None:
                vente_a_reprendre = {"deja_reprise": True}
            else:
                lignes_reprises, noms_ecartes = resultat_de_la_reprise
                vente_a_reprendre = {
                    "lignes": lignes_reprises,
                    "noms_ecartes": noms_ecartes,
                }

        # --- Grille des tables (mode restaurant) ---
        # La grille couvre l'ecran de vente tant qu'aucune table n'est choisie.
        # Une vente en pause se reprend toujours au comptoir, sans table : la caisse
        # s'ouvre alors directement sur l'ecran de vente, comme apres « Continuer sans
        # table » (cotton/tables_definition.html). Le bouton « Tables » de l'en-tete
        # ramene la grille. C'est aussi le cas quand la vente est deja reprise : le
        # bandeau qui le dit s'affiche sur l'ecran de vente.
        # / The table grid covers the sales screen while no table is chosen. A resumed
        # paused sale is always a counter sale: no grid, as after "Continue without table".
        afficher_la_grille_des_tables = True
        if id_table is not None:
            afficher_la_grille_des_tables = False
        if vente_a_reprendre is not None:
            afficher_la_grille_des_tables = False

        # --- Partage commence au comptoir, repris depuis l'ecran Ventes (?partage=) ---
        # « Reprendre » de l'encadre des ventes en attente ouvre la caisse avec l'uuid de
        # la vente de l'addition. Seulement une addition partagee du comptoir
        # (services_addition_partagee.ventes_partagees_du_comptoir), de CE point de
        # vente : sa page de partage s'ouvre au chargement
        # (partial/_reprendre_le_partage.html). Sinon rien : la caisse s'ouvre normalement.
        # / Started sharing resumed from the Sales screen: reopen its sharing page.
        uuid_addition_a_reprendre = ""
        uuid_du_partage_demande = request.GET.get("partage", "")
        if id_table is None and uuid_du_partage_demande:
            try:
                addition_a_reprendre = (
                    ventes_partagees_du_comptoir()
                    .filter(uuid=uuid_du_partage_demande, point_de_vente=pv)
                    .first()
                )
            except (ValueError, DjangoValidationError):
                addition_a_reprendre = None
            if addition_a_reprendre is not None:
                uuid_addition_a_reprendre = str(addition_a_reprendre.uuid)

        # --- Construire le dict PV au format attendu par les templates ---
        # --- Build POS dict in the format expected by templates ---
        pv_dict = {
            "id": str(pv.uuid),
            "name": pv.name,
            "icon": pv.icon or "",
            "comportement": pv.comportement,
            "service_direct": pv.service_direct,
            "afficher_les_prix": pv.afficher_les_prix,
            "articles": articles,
        }

        # --- Le dict « card » (responsable) au format attendu par les templates ---
        # --- The "card" dict (manager) in the format expected by templates ---
        card_dict = _construire_card_dict(responsable)

        # --- Tables (mode restaurant) ---
        # --- Tables (restaurant mode) ---
        tables_list = []
        if pv.accepte_commandes:
            tables_qs = (
                Table.objects.filter(archive=False)
                .select_related("categorie")
                .order_by("poids", "name")
            )
            for table in tables_qs:
                # Categorie de la table, en texte : "" si la table n'en a pas.
                # / Table category as plain strings: "" when it has none.
                categorie_id = ""
                categorie_nom = ""
                categorie_icone = ""
                if table.categorie is not None:
                    categorie_id = str(table.categorie.pk)
                    categorie_nom = table.categorie.name
                    categorie_icone = table.categorie.icon or ""

                tables_list.append(
                    {
                        "id": str(table.uuid),
                        "name": table.name,
                        "statut": table.statut,
                        "categorie_id": categorie_id,
                        "categorie_nom": categorie_nom,
                        "categorie_icone": categorie_icone,
                    }
                )

        # Onglets de la grille des tables : un onglet par categorie de table.
        # Seules les categories qui ont au moins une table ont un onglet.
        # Les tables sans categorie (dont celles creees en caisse) vont dans un
        # dernier onglet « Autres ». Les tables gardent l'ordre poids puis nom.
        # Lu par cotton/tables_definition.html.
        # / Table grid tabs: one tab per table category, "Others" last.
        onglets_des_tables = []
        onglet_par_id_de_categorie = {}
        tables_sans_categorie = []
        for table in tables_list:
            id_de_la_categorie = table["categorie_id"]
            if not id_de_la_categorie:
                tables_sans_categorie.append(table)
                continue
            if id_de_la_categorie not in onglet_par_id_de_categorie:
                onglet_par_id_de_categorie[id_de_la_categorie] = {
                    "id": id_de_la_categorie,
                    "nom": table["categorie_nom"],
                    "icone": table["categorie_icone"],
                    "tables": [],
                }
            onglet_par_id_de_categorie[id_de_la_categorie]["tables"].append(table)

        # Les onglets suivent l'ordre alphabetique des categories (ordre du modele).
        # / Tabs follow the categories' alphabetical order (model ordering).
        for onglet in sorted(
            onglet_par_id_de_categorie.values(), key=lambda onglet: onglet["nom"]
        ):
            onglets_des_tables.append(onglet)

        if tables_sans_categorie:
            onglets_des_tables.append(
                {
                    "id": "sans-categorie",
                    "nom": _("Autres"),
                    "icone": "",
                    "tables": tables_sans_categorie,
                }
            )

        # Compte des tables par statut, ecrit dans l'en-tete de la grille
        # (cotton/tables_definition.html) : il remplace la legende.
        # / Table count per status, written in the grid header instead of a legend.
        compte_des_tables = {
            "libres": sum(1 for table in tables_list if table["statut"] == Table.LIBRE),
            "occupees": sum(1 for table in tables_list if table["statut"] == Table.OCCUPEE),
            "servies": sum(1 for table in tables_list if table["statut"] == Table.SERVIE),
        }

        # Couleurs de statut des tables (mode restaurant)
        # Table status colors (restaurant mode) :
        #   "S" = Servie (served) → orange
        #   "O" = Occupée (occupied) → rouge / red
        #   "L" = Libre (free) → vert / green
        couleurs_statut_tables = {
            "S": "--orange01",
            "O": "--rouge01",
            "L": "--vert02",
        }

        # Configuration globale de l'interface caisse (singleton, get_or_create)
        # Global POS interface configuration (singleton, get_or_create)
        laboutik_config = LaboutikConfiguration.get_solo()

        context = {
            "hostname_client": "",
            # Cle d'idempotence des envois du panier (« Ajouter a la table », « Mettre
            # en pause ») : posee dans #addition-form (cotton/addition.html), renouvelee
            # par chaque envoi reussi. Voir _executer_un_envoi_une_seule_fois().
            # / Idempotency key of cart sends, renewed by each successful send.
            "cle_idempotence_envoi": uuid_module.uuid4(),
            "state": state,
            "stateJson": dumps(state),
            # "pv" et "card" : noms courts imposés par les templates cotton et JS existants
            # "pv" and "card": short names required by existing cotton templates and JS
            "pv": pv_dict,
            "card": card_dict,
            "categories": categories,
            "categoriy_angry": CATEGORIE_PAR_DEFAUT,
            "tables": tables_list,
            "compte_des_tables": compte_des_tables,
            "onglets_des_tables": onglets_des_tables,
            "table_status_colors": couleurs_statut_tables,
            "title": titre_page,
            "currency_data": CURRENCY_DATA,
            # UUID de l'article "paiement fractionné" — permet de scinder un paiement
            # UUID of the "split payment" article — allows splitting a payment
            "uuidArticlePaiementFractionne": "42ffe511-d880-4964-9b96-0981a9fe4071",
            "id_table": id_table,
            # Nom de la table choisie, affiche dans le bouton Tables de l'en-tete
            # / Selected table name, shown in the header Tables button
            "nom_table": nom_table,
            # Touche « Partager » du clavier resto : le PV accepte especes, CB ou
            # cheque. Le panier est verifie a l'ouverture (_raison_du_refus_du_partage).
            # / Restaurant "Share" key: the PV accepts cash, card or cheque.
            "partage_possible": (
                pv.accepte_especes or pv.accepte_carte_bancaire or pv.accepte_cheque
            ),
            # Bandeau de la table en tete du ticket (services_table.resume_de_l_addition)
            # / Table banner on top of the ticket
            "addition_de_table": addition_de_table,
            # Partage commence au comptoir, repris depuis l'ecran Ventes (?partage=) :
            # sa page se rouvre au chargement (partial/_reprendre_le_partage.html).
            # / Started sharing resumed from the Sales screen: its page reopens on load.
            "uuid_addition_a_reprendre": uuid_addition_a_reprendre,
            # Lignes d'une vente en pause reprise (?reprendre=<uuid>)
            # / Lines of a resumed paused sale
            "vente_a_reprendre": vente_a_reprendre,
            # Grille des tables par-dessus l'ecran de vente, en mode restaurant
            # (views/common_user_interface.html)
            # / Table grid over the sales screen
            "afficher_la_grille_des_tables": afficher_la_grille_des_tables,
            "url_de_la_grille_des_tables": _url_de_la_grille_des_tables(
                str(pv.uuid), type_app
            ),
            "laboutik_config": laboutik_config,
            # Mode ecole : active le bandeau SIMULATION dans header.html (LNE exigence 5)
            # / Training mode: enables SIMULATION banner in header.html (LNE req. 5)
            "mode_ecole": laboutik_config.mode_ecole,
            # Version du logiciel pour le footer (LNE exigence 21)
            # / Software version for the footer (LNE requirement 21)
            "version_logiciel": _lire_version(),
            # Pour l'injection conditionnelle de cordova.js afin de récupérer les plugin
            "type_app": type_app,
        }
        return render(request, template_name, context)


    # ----------------------------------------------------------------------- #
    # Mode restaurant : creer une table depuis la caisse et la choisir         #
    # Restaurant mode: create a table from the POS and select it              #
    # ----------------------------------------------------------------------- #
    @action(
        detail=False,
        methods=["post"],
        url_path="ajouter_table",
        url_name="ajouter_table",
    )
    def ajouter_table(self, request):
        """
        POST /laboutik/caisse/ajouter_table/
        Cree une table et la choisit.
        / Creates a table and selects it.

        LOCALISATION : laboutik/views.py

        Envoye par la modale « Nouvelle table » (cotton/tables_definition.html),
        formulaire classique : rechargement complet de la page.

        Corps (POST form) :
        - uuid_pv, type_app : le point de vente et le type d'appareil
        - nouvelle_table : nom de la table (peut etre vide)

        FLUX :
        1. Verifie le point de vente et l'acces du responsable de la session.
        2. Cree la Table : statut LIBRE, ephemere.
           Nom vide -> « Table N ». Nom deja pris -> on reprend cette table
           (desarchivee si besoin) au lieu d'en creer une seconde.
        3. Redirige en GET vers point_de_vente avec id_table=<la table> :
           l'ecran « Commande table X » s'affiche.
           Le GET apres le POST evite de recreer la table si on recharge la page.
        """
        uuid_pv = request.POST.get("uuid_pv")
        type_app = request.POST.get("type_app", "unknown")

        try:
            pv = PointDeVente.objects.get(uuid=uuid_pv)
        except (PointDeVente.DoesNotExist, ValueError):
            raise Http404(_("Point de vente introuvable"))

        _valider_acces_au_point_de_vente(request, uuid_pv)

        nom_de_la_nouvelle_table = request.POST.get("nouvelle_table", "").strip()[:200]

        # Nom vide : premier « Table N » libre (les noms sont uniques en base).
        # / Empty name: first free "Table N" (names are unique in DB).
        if not nom_de_la_nouvelle_table:
            numero_de_table = Table.objects.count() + 1
            while Table.objects.filter(name=f"Table {numero_de_table}").exists():
                numero_de_table += 1
            nom_de_la_nouvelle_table = f"Table {numero_de_table}"

        table_choisie, table_creee = Table.objects.get_or_create(
            name=nom_de_la_nouvelle_table,
            defaults={"statut": Table.LIBRE, "ephemere": True},
        )

        # Nom deja pris : on reprend la table existante, avec son statut.
        # Archivee, elle revient dans la grille.
        # / Existing name: reuse that table as is; an archived one comes back.
        if not table_creee and table_choisie.archive:
            table_choisie.archive = False
            table_choisie.save(update_fields=["archive"])

        parametres_de_la_table_choisie = urlencode({
            "uuid_pv": str(pv.uuid),
            "type_app": type_app,
            "id_table": str(table_choisie.uuid),
        })
        return redirect(
            f"{reverse('laboutik-caisse-point_de_vente')}?{parametres_de_la_table_choisie}"
        )

    # ----------------------------------------------------------------------- #
    # Interface direct pour gèrer le contenu d'une carte cashless             #
    # ----------------------------------------------------------------------- #
    @action(
        detail=False,
        methods=["get"],
        url_path="managed_card",
        url_name="managed_card",
    )
    def managed_card(self, request):
        uuid_pv = request.GET.get("uuid_pv") or None

        # --- Charger le point de vente depuis la DB ---
        # --- Load the point of sale from DB ---
        try:
            pv = PointDeVente.objects.get(uuid=uuid_pv)
            state = _construire_state(pv, user=request.user)
        except (PointDeVente.DoesNotExist, ValueError):
            raise Http404(_("Point de vente introuvable"))

        # logger.info("-----------------------------------------------------")
        # logger.info(f"pv = {vars(pv)}")
        
        template_name = 'laboutik/partial/hx_managed_card.html'
        list_payment = []
        if state["accepte_especes"]:
            list_payment.append({
                "name": "espece",
                "trad": _("espèce")
            })
        if state["accepte_carte_bancaire"]:
            list_payment.append({
                "name": "carte_bancaire",
                "trad": _("carte bancaire")
            })
        if state["accepte_cheque"]:
            list_payment.append({
                "name": "CH",
                "trad": _("chèque")
            })

        context = {
            "list_payment": list_payment,
            "state": state
        }
        return render(request, template_name, context)


    # ----------------------------------------------------------------------- #
    #  Cloture de caisse (Phase 5)                                             #
    #  Cash register closure (Phase 5)                                         #
    # ----------------------------------------------------------------------- #

    def _abandonner_les_additions_et_les_pauses(
        self,
        additions_non_encaissees,
        ventes_en_pause_a_la_cloture,
    ):
        """
        Le choix « abandonner » du bouton de cloture : additions et pauses abandonnees.
        / The "abandonner" choice of the closure button.

        LOCALISATION : laboutik/views.py

        1. Les additions non encaissees sont abandonnees : ventes annulees, tables LIBRES.
           Leurs articles ont ete servis sans etre payes : leur stock sort en perte
           (services_table._sortir_le_stock_de_l_addition_en_perte).
           Une addition reglee ou partiellement payee entre-temps sur un autre
           terminal est epargnee (services_table.abandonner_les_additions_ouvertes).
        2. Les ventes en pause sont effacees, avec leurs lignes O et leur vente (rien
           n'avait ete encaisse, leur stock reserve redevient disponible).

        Appelee par cloturer(), AVANT la creation de la J : la J voit alors l'etat
        d'apres l'abandon. Son bloc « Additions ouvertes » ne liste pas les additions
        abandonnees, et les mouvements de perte sont deja ecrits.
        / Called by cloturer() BEFORE the J is created: the J sees the state after the
        abandonment (no abandoned bill listed, loss movements already written).

        :param additions_non_encaissees: liste lue par additions_de_tables_non_encaissees
        :param ventes_en_pause_a_la_cloture: ventes en pause lues par ventes_en_pause
        """
        if additions_non_encaissees:
            resultat_de_l_abandon = abandonner_les_additions_ouvertes()
            for vente_epargnee in resultat_de_l_abandon["epargnees"]:
                logger.warning(
                    f"[{connection.schema_name}] Clôture forcée : l'addition "
                    f"{vente_epargnee.uuid} est épargnée (statut {vente_epargnee.statut}"
                    f" ou part déjà payée)."
                )
        if ventes_en_pause_a_la_cloture:
            supprimer_toutes_les_ventes_en_pause()

    def _terminer_le_service(self):
        """
        Les tables occupees redeviennent libres, sauf celles qui ont une vente EN_ATTENTE
        (`Vente.table`) : une table a pu commander apres les controles de la cloture, ou
        « garder » les a laissees ouvertes. Son addition reste a encaisser.
        / Occupied tables become FREE, except those with a pending sale.

        LOCALISATION : laboutik/views.py

        Appelee par / Called by : cloturer(), apres la J.
        """
        tables_qui_ont_une_addition_en_attente = Vente.objects.filter(
            table__isnull=False,
            statut=Vente.Statut.EN_ATTENTE,
        ).values("table_id")

        Table.objects.filter(
            statut__in=[Table.OCCUPEE, Table.SERVIE],
        ).exclude(
            pk__in=tables_qui_ont_une_addition_en_attente,
        ).update(statut=Table.LIBRE)

    @action(detail=False, methods=["post"], url_path="cloturer", url_name="cloturer")
    def cloturer(self, request):
        """
        POST /laboutik/caisse/cloturer/
        Le « Z de fin de service » : cree la cloture journaliere unique du lieu (la J,
        `comptabilite.ClotureCaisse`), puis annule les commandes de table ouvertes et
        libere les tables, imprime le ticket Z et affiche l'ecran du Z.
        / The end-of-service Z: creates the venue's single daily closure (J), cancels
        open table orders, frees the tables, prints the Z ticket, shows the Z screen.

        LOCALISATION : laboutik/views.py

        FLUX :
        1. Validation (point de vente, carte primaire en mode gerant : refus en 400
           dans #messages sinon).
        2. `comptabilite.tasks.creer_la_cloture_journaliere_de_la_caisse` : la J, avec
           l'operateur et le point de vente. Rien a cloturer (aucune vente reglee ni
           part recue depuis la derniere J) : 400, aucun autre effet, sauf avec
           forcer=abandonner.
        3. Avant la J : s'il reste des tables non encaissees, des additions partagees
           du comptoir ou des ventes en pause, une alerte
           (hx_cloture_tables_ouvertes.html) et rien n'est cloture, sauf avec
           `forcer` : « garder » (tout reste ouvert, les tables sans addition se
           liberent) ou « abandonner » / « 1 » (additions sans part payee abandonnees,
           ventes en pause supprimees). Avec « abandonner », l'abandon
           (`_abandonner_les_additions_et_les_pauses`) a lieu AVANT la J : le Z ne liste
           pas les additions abandonnees. La liberation des tables
           (`_terminer_le_service`) a lieu apres la J. Avec « abandonner » et sans J :
           ces effets ont lieu, puis un message (pas de Z).
        4. Les demandes au broker, chacune protegee (un echec est journalise) : le
           ticket Z, sur l'imprimante du terminal, trace (type CLOT, lien vers la J) ;
           la demande d'e-mail automatique (aucun pour une J : son Z part dans le
           recap du matin des admins).
        5. L'ecran du Z : l'essentiel du rapport stocke dans la J.
        """
        # --- 1. Valider les donnees (uuid_pv, forcer) ---
        # --- 1. Validate input (uuid_pv, forcer) ---
        serializer = ClotureSerializer(data=request.data)
        if not serializer.is_valid():
            premiere_erreur = next(iter(serializer.errors.values()))[0]
            context_erreur = {
                "msg_type": "warning",
                "msg_content": str(premiere_erreur),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        uuid_pv = serializer.validated_data["uuid_pv"]

        # --- 2. Seul un responsable en MODE GERANT peut cloturer ---
        # La J couvre tout le lieu : le responsable n'a pas besoin d'avoir acces
        # au point de vente d'ou il clique. Le mode gerant est LU EN BASE via la
        # session (ResponsableCaisse.edit_mode), jamais une valeur envoyee par le
        # navigateur.
        # Le refus est rendu dans #messages (HX-Retarget) : la popup s'affiche
        # par-dessus l'ecran Ventes, qui reste en place.
        # / 2. Only a manager in MANAGER MODE may close (read from the database
        #   through the session).
        responsable = responsable_de_la_session(request)
        if not responsable.edit_mode:
            logger.warning(
                f"Cloture refusee : le responsable {uuid_court(responsable.uuid)} "
                f"n'est pas en mode gerant."
            )
            context_erreur = {
                "msg_type": "warning",
                "msg_content": _(
                    "Seul un responsable en mode gérant peut clôturer les caisses."
                ),
                "selector_bt_retour": "#messages",
            }
            reponse_de_refus = render(
                request,
                "laboutik/partial/hx_messages.html",
                context_erreur,
                status=400,
            )
            reponse_de_refus["HX-Retarget"] = "#messages"
            reponse_de_refus["HX-Reswap"] = "outerHTML"
            return reponse_de_refus

        # --- 3. Charger le point de vente ---
        # --- 3. Load the point of sale ---
        try:
            point_de_vente = PointDeVente.objects.get(uuid=uuid_pv)
        except PointDeVente.DoesNotExist:
            context_erreur = {
                "msg_type": "warning",
                "msg_content": _("Point de vente introuvable"),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=404
            )

        # --- 3 bis. Des additions ou des pauses restent ouvertes ---
        # Les lignes des tables sont deja ecrites et leur stock est reserve. Une addition
        # partagee du comptoir (sans table, avec une part payee) reste aussi ouverte.
        # Sans choix du caissier, on montre l'alerte (hx_cloture_tables_ouvertes.html)
        # et rien n'est cloture. Avec « garder », tout reste ouvert et passe au service
        # suivant. Avec « abandonner » (ou l'ancienne valeur « 1 »), les additions sans
        # part payee sont abandonnees et les pauses supprimees a l'etape 4, avant la J.
        # / 3b. Open bills or pauses. No choice: show the alert, close nothing.
        #   "garder": everything stays open. "abandonner" (or legacy "1"): give up
        #   unpaid bills and delete pauses at step 5.
        choix_du_caissier = serializer.validated_data.get("forcer")
        veut_abandonner = choix_du_caissier in ("abandonner", "1")
        additions_non_encaissees = additions_de_tables_non_encaissees()
        additions_partagees_du_comptoir = additions_partagees_en_cours()
        ventes_en_pause_a_la_cloture = ventes_en_pause()
        reste_quelque_chose = (
            additions_non_encaissees
            or additions_partagees_du_comptoir
            or ventes_en_pause_a_la_cloture
        )
        if reste_quelque_chose and choix_du_caissier is None:
            reponse = render(
                request,
                "laboutik/partial/hx_cloture_tables_ouvertes.html",
                {
                    "additions": additions_non_encaissees,
                    "additions_du_comptoir": additions_partagees_du_comptoir,
                    "ventes_en_pause": ventes_en_pause_a_la_cloture,
                    "uuid_pv": str(uuid_pv),
                },
            )
            # Le bouton de cloture vise #ventes-zone : l'alerte va dans #messages.
            # / The closure button targets #ventes-zone: the alert goes to #messages.
            reponse["HX-Retarget"] = "#messages"
            reponse["HX-Reswap"] = "outerHTML"
            return reponse

        # --- 4. Abandon (seulement avec « abandonner »), puis la J unique du lieu ---
        # L'abandon passe AVANT la J : les additions abandonnees sont annulees quand la J
        # calcule son bloc « Additions ouvertes » (elles n'y figurent pas), et les
        # mouvements de stock en perte sont deja ecrits. Avec « garder », rien n'est
        # abandonne : les additions restent ouvertes et la J les liste.
        # / Abandonment runs BEFORE the J: abandoned bills are already cancelled when
        #   the J builds its "open bills" block; "garder" abandons nothing.
        if veut_abandonner:
            self._abandonner_les_additions_et_les_pauses(
                additions_non_encaissees,
                ventes_en_pause_a_la_cloture,
            )

        # La J : HORS de toute transaction : la creation de la J prend le verrou des ventes
        # dans une transaction courte et DURABLE (`atomic(durable=True)`). Ne jamais
        # entourer cet appel d'un `atomic()` : il leverait RuntimeError.
        # / 4. The venue's single J. OUTSIDE any transaction: never wrap this call in
        #   atomic() (durable step inside).
        operateur = _operateur_de_la_caisse(request)
        cloture = creer_la_cloture_journaliere_de_la_caisse(
            responsable=operateur,
            point_de_vente=point_de_vente,
        )

        # Rien a cloturer : aucune vente reglee ni part recue depuis la derniere J.
        # Aucune cloture vide. Sans « abandonner », aucun autre effet : « garder » ne
        # change rien, et un 2e appui (double clic) tombe ici.
        # / Nothing to close. No empty closure. Without "abandonner", no other effect:
        #   "garder" changes nothing, and a double tap lands here.
        # Le message va dans #messages (HX-Retarget), comme l'alerte : l'ecran Ventes
        # reste en place dessous. Rendu dans #ventes-zone, il remplacerait l'ecran,
        # et le bouton de l'alerte le cacherait aussitot.
        # / The message goes to #messages, like the alert: the Sales screen stays.
        if cloture is None and not veut_abandonner:
            context_erreur = {
                "msg_type": "warning",
                "msg_content": _("Aucune vente à clôturer"),
                "selector_bt_retour": "#messages",
            }
            reponse_rien_a_cloturer = render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )
            reponse_rien_a_cloturer["HX-Retarget"] = "#messages"
            reponse_rien_a_cloturer["HX-Reswap"] = "outerHTML"
            return reponse_rien_a_cloturer

        # --- 5. Fin de service : les tables se liberent ---
        # Ces effets ont lieu MEME sans J avec « abandonner » : une soiree ou aucune
        # table n'a ete encaissee doit quand meme pouvoir liberer ses tables. Les tables
        # qui gardent une addition en attente (« garder ») restent occupees.
        # / 5. End of service: tables are freed, even without a J with "abandonner".
        self._terminer_le_service()

        if cloture is None:
            context_fin_de_service = {
                "action": "window.location.reload();",
                "msg_type": "success",
                "msg_content": _(
                    "Aucune vente à clôturer. Les tables non encaissées et les "
                    "ventes en pause ont été abandonnées."
                ),
                "selector_bt_retour": "#messages",
            }
            reponse_fin_de_service = render(
                request, "laboutik/partial/hx_messages.html", context_fin_de_service
            )
            reponse_fin_de_service["HX-Retarget"] = "#messages"
            reponse_fin_de_service["HX-Reswap"] = "outerHTML"
            return reponse_fin_de_service

        # --- 6. Imprimer le Ticket Z sur l'imprimante du terminal qui cloture ---
        #
        # La cloture est GLOBALE au lieu (elle couvre tous les points de vente), mais son
        # ticket sort sur l'imprimante de l'appareil qui la declenche : c'est l'operateur
        # qui est devant, c'est lui qui doit recuperer le papier.
        # / The closure is GLOBAL to the venue, but its ticket prints on the printer of the
        # device that triggered it: the operator is standing right there.
        # Chaque impression d'un Z est tracee (LNE exigence 9) : la tache d'impression
        # ecrit un `ImpressionLog` lie a la J, et marque DUPLICATA une 2e impression.
        # / Every Z print is logged, linked to the J; a 2nd print is a DUPLICATE.
        #
        # Les demandes au broker (impression, e-mail) viennent APRES les effets du
        # bouton, et chacune est protegee : un broker tombe est journalise, la J et
        # l'ecran du Z restent (la J est deja enregistree).
        # / Broker requests come AFTER the button's effects, each one protected: a
        #   broker failure is logged, the J and the Z screen remain.
        # La mise en forme du ticket est dans le meme `try` que la demande
        # d'impression : un rapport illisible par le formatage ne casse pas l'ecran
        # du Z, la J est deja enregistree.
        # / Formatting is in the same `try` as the print request: a formatting
        # error does not break the Z screen, the J is already saved.
        printer_de_ce_terminal = imprimante_du_terminal(request.user)
        if printer_de_ce_terminal:
            try:
                ticket_z_data = _ticket_z_avec_sa_trace(cloture, operateur)
                imprimer_async.delay(
                    str(printer_de_ce_terminal.pk),
                    ticket_z_data,
                    connection.schema_name,
                )
            except Exception:
                logger.exception(
                    f"[{connection.schema_name}] Échec de la demande d'impression "
                    f"du Z n° {cloture.numero_sequentiel}."
                )

        # La demande d'e-mail automatique : rien pour une J, son ticket Z part dans
        # le recap du matin des admins (`Administration/recap_quotidien.py`).
        # / Automatic e-mail request: nothing for a J, its Z goes in the morning recap.
        try:
            demander_l_email_automatique_si_configure(connection.schema_name, cloture)
        except Exception:
            logger.exception(
                f"[{connection.schema_name}] Échec de la demande d'e-mail "
                f"du Z n° {cloture.numero_sequentiel}."
            )

        # --- 7. Logger / Log ---
        logger.info(
            f"Cloture caisse: PV={point_de_vente.name}, "
            f"J n° {cloture.numero_sequentiel}, total={cloture.total_general}cts, "
            f"perpetuel={cloture.total_perpetuel}cts, "
            f"operations={cloture.nombre_transactions}"
        )

        # --- 8. L'ecran du Z ---
        # L'essentiel du rapport stocke dans la J, mis en forme par
        # `comptabilite/presentation.py` (aucune regle d'affichage recopiee ici) :
        # chiffre d'affaires, encaissements par moyen, tiroir, reconciliation. Le Z
        # couvre aussi les ventes en ligne : le reste est sur la fiche de l'admin,
        # que la caisse n'ouvre pas.
        # / The Z screen: the essential sections of the J's stored report, formatted
        #   by comptabilite/presentation.py; the rest is on the admin page.
        context = _contexte_de_l_ecran_du_z(cloture)
        return render(request, "laboutik/partial/hx_cloture_rapport.html", context)

    # ----------------------------------------------------------------------- #
    #  Duplicata du ticket Z (seul geste de l'ecran du Z, avec « Fermer »)     #
    #  Z ticket duplicate (the Z screen's only action, besides "Close")        #
    # ----------------------------------------------------------------------- #

    @action(
        detail=True,
        methods=["post"],
        url_path="imprimer_duplicata_z",
        url_name="imprimer_duplicata_z",
    )
    def imprimer_duplicata_z(self, request, pk=None):
        """
        POST /laboutik/caisse/<uuid>/imprimer_duplicata_z/
        Re-imprime le ticket Z d'une cloture, sur l'imprimante du terminal qui le
        demande. Appele par le bouton « Imprimer un duplicata » de l'ecran du Z
        (hx_cloture_rapport.html).
        / Reprints a closure's Z ticket on the requesting terminal's printer.

        LOCALISATION : laboutik/views.py

        La tache d'impression compte les impressions de la J (`ImpressionLog`, type
        CLOT) : un Z deja imprime ressort marque DUPLICATA (LNE exigence 9).
        La caisse ne telecharge et n'envoie aucun rapport : c'est le role de
        l'admin (fiche de la cloture).
        / The print task counts the J's prints: an already printed Z comes out as
        DUPLICATE. Downloads and e-mails are admin-only.

        Les refus repondent en 400 : la caisse n'affiche que les 400 et les 422
        (laboutik/base.html, htmx:beforeSwap).
        / Refusals answer 400: the register only swaps 400 and 422.
        """
        cloture = get_object_or_404(ClotureCaisseUnique, uuid=pk)

        printer_de_ce_terminal = imprimante_du_terminal(request.user)
        if not printer_de_ce_terminal:
            return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Aucune imprimante configurée pour ce terminal"),
                },
                status=400,
            )

        # La demande d'impression part au broker (Celery). Un broker en panne ne doit
        # pas donner une erreur 500 : l'erreur est journalisee et la caisse le dit.
        # / The print request goes to the broker; a broken broker gives a message.
        operateur = _operateur_de_la_caisse(request)
        try:
            ticket_z_data = _ticket_z_avec_sa_trace(cloture, operateur)
            imprimer_async.delay(
                str(printer_de_ce_terminal.pk),
                ticket_z_data,
                connection.schema_name,
            )
        except Exception:
            logger.exception(
                f"[{connection.schema_name}] Échec de la demande d'impression "
                f"du duplicata du Z n° {cloture.numero_sequentiel}."
            )
            return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                {
                    "msg_type": "warning",
                    "msg_content": _(
                        "Le duplicata n'a pas pu être envoyé à l'imprimante. "
                        "Réessayez plus tard."
                    ),
                },
                status=400,
            )

        return render(
            request,
            "laboutik/partial/hx_print_feedback.html",
            {
                "msg_type": "success",
                "msg_content": _("Duplicata envoyé à l'imprimante"),
            },
        )

    # ----------------------------------------------------------------------- #
    #  Imprimer Ticket X (consultation temporaire, pas de cloture)             #
    #  Print Ticket X (temporary consultation, no closure)                     #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["post"],
        url_path="imprimer-ticket-x",
        url_name="imprimer_ticket_x",
    )
    def imprimer_ticket_x(self, request):
        """
        POST /laboutik/caisse/imprimer-ticket-x/
        Imprime un Ticket X (instantane du service en cours) sur l'imprimante du PV.
        Le Ticket X n'est pas persiste en base — c'est une consultation temporaire.
        / Prints an X-ticket (snapshot of the current shift) on the POS printer.
        The X-ticket is not persisted in the database — it's a temporary consultation.

        LOCALISATION : laboutik/views.py
        """
        uuid_pv = request.POST.get("uuid_pv", "")

        # Le point de vente n'est plus utilise pour trouver l'imprimante (c'est le
        # terminal qui la porte), mais on continue de valider qu'il existe : un POST
        # qui reference un point de vente inconnu est une requete malformee.
        # / The point of sale no longer carries the printer, but we still validate it
        # exists: a POST referencing an unknown one is a malformed request.
        try:
            PointDeVente.objects.get(uuid=uuid_pv)
        except (PointDeVente.DoesNotExist, ValueError):
            return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Point de vente introuvable"),
                },
                status=404,
            )

        # Le ticket X sort sur l'imprimante du terminal qui le demande.
        # / The X-ticket prints on the requesting terminal's printer.
        printer_de_ce_terminal = imprimante_du_terminal(request.user)
        if not printer_de_ce_terminal:
            return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                {
                    "msg_type": "warning",
                    "msg_content": _(
                        "Aucune imprimante configurée pour ce terminal"
                    ),
                },
                status=400,
            )

        # Calculer le rapport du service en cours / Compute current shift report
        datetime_ouverture = _calculer_datetime_ouverture_service()
        if datetime_ouverture is None:
            return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Aucune vente en cours — rien a imprimer"),
                },
                status=400,
            )

        # Le rapport X du service en cours : le rapport des ventes unique, de la fin de
        # la derniere J jusqu'a maintenant, jamais stocke.
        # / The current service X report: the single sales report, never stored.
        rapport_du_service = RapportDesVentes(
            datetime_ouverture, dj_timezone.now(), mode=MODE_SERVICE
        ).rapport_x()
        ticket_data = formatter_ticket_x(rapport_du_service, datetime_ouverture)

        # La demande d'impression part au broker (Celery). Un broker en panne ne doit
        # pas donner une erreur 500 : l'erreur est journalisée et la caisse le dit.
        # / The print request goes to the broker; a broken broker gives a message.
        schema_name = connection.schema_name
        try:
            imprimer_async.delay(
                str(printer_de_ce_terminal.pk),
                ticket_data,
                schema_name,
            )
        except Exception:
            logger.exception(
                f"[{schema_name}] Échec de la demande d'impression du ticket X."
            )
            return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                {
                    "msg_type": "warning",
                    "msg_content": _(
                        "Le ticket X n'a pas pu être envoyé à l'imprimante. "
                        "Réessayez plus tard."
                    ),
                },
                status=503,
            )

        return render(
            request,
            "laboutik/partial/hx_print_feedback.html",
            {
                "msg_type": "success",
                "msg_content": _("Ticket X envoye a l'imprimante"),
            },
        )

    # ----------------------------------------------------------------------- #
    #  Export fiscal — archive ZIP signee HMAC pour l'administration fiscale   #
    #  Fiscal export — HMAC-signed ZIP archive for tax administration          #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["get", "post"],
        url_path="export-fiscal",
        url_name="export_fiscal",
    )
    def export_fiscal(self, request):
        """
        GET /laboutik/caisse/export-fiscal/
        Affiche le formulaire : date de debut obligatoire, date de fin facultative.
        / Shows the form: start date required, end date optional.

        POST /laboutik/caisse/export-fiscal/
        Genere et telecharge l'archive ZIP signee HMAC, sur 365 jours au plus.
        / Generates and downloads the HMAC-signed ZIP archive, 365 days at most.

        LOCALISATION : laboutik/views.py

        FLUX :
        1. GET : affiche le formulaire (template hx_export_fiscal.html)
        2. POST : valide les dates, genere les fichiers, calcule les hash,
           empaquete en ZIP, journalise l'operation, renvoie le ZIP.
        / 1. GET: shows the form
        2. POST: validates dates, generates files, computes hashes,
           packages into ZIP, logs the operation, returns the ZIP.
        """
        from laboutik.archivage import reponse_de_l_export_fiscal

        if request.method == "GET":
            # Detecter si la requete vient de l'admin (HTMX) ou d'un acces direct (POS)
            # Si HTMX : renvoyer le partial admin Unfold (charge dans la card)
            # Si direct : renvoyer la page POS complete
            # / Detect if request comes from admin (HTMX) or direct access (POS)
            # TODO : retirer avec la fiche H-2 cette branche de l'ancienne liste admin
            # des clôtures de la caisse, qui n'est pas enregistrée dans l'admin.
            # / TODO: remove with sheet H-2 (the old admin closure list is unregistered).
            est_requete_htmx = request.headers.get("HX-Request") == "true"
            if est_requete_htmx:
                return render(
                    request,
                    "admin/cloture/export_fiscal_form.html",
                    {
                        "form_action_url": request.path,
                        "cancel_url": request.headers.get(
                            "HX-Current-URL", "/admin/laboutik/cloturecaisse/"
                        ),
                    },
                )
            return render(request, "laboutik/partial/hx_export_fiscal.html")

        # --- POST : generation de l'archive ZIP, par la logique commune ---
        # La meme fonction sert l'admin de la comptabilite (comptabilite/admin.py).
        # / POST: ZIP archive generation, through the shared logic (also used by the
        # accounting admin).
        return reponse_de_l_export_fiscal(request)

    # ----------------------------------------------------------------------- #
    #  Export FEC — fichier des ecritures comptables (18 colonnes)              #
    #  FEC export — accounting entries file (18 columns)                        #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["get", "post"],
        url_path="export-fec",
        url_name="export_fec",
    )
    def export_fec(self, request):
        """
        GET /laboutik/caisse/export-fec/
        Affiche le formulaire avec dates debut/fin optionnelles.
        / Shows the form with optional start/end dates.

        POST /laboutik/caisse/export-fec/
        Genere et telecharge le fichier FEC (TSV 18 colonnes).
        / Generates and downloads the FEC file (18-column TSV).

        LOCALISATION : laboutik/views.py
        """
        from datetime import date as date_type

        from django.db import connection
        from django.http import HttpResponse

        from laboutik.fec import generer_fec
        from laboutik.models import ClotureCaisse

        if request.method == "GET":
            # Detecter si la requete vient de l'admin (HTMX) ou d'un acces direct (POS)
            # / Detect if request comes from admin (HTMX) or direct access (POS)
            # TODO : même retrait H-2 que la branche HTMX d'`export_fiscal`.
            # / TODO: same H-2 removal as the HTMX branch of `export_fiscal`.
            est_requete_htmx = request.headers.get("HX-Request") == "true"
            if est_requete_htmx:
                return render(
                    request,
                    "admin/cloture/export_fec_form.html",
                    {
                        "form_action_url": request.path,
                        "cancel_url": request.headers.get(
                            "HX-Current-URL", "/admin/laboutik/cloturecaisse/"
                        ),
                    },
                )
            return render(request, "laboutik/partial/hx_export_fiscal.html")

        # --- POST : generation du fichier FEC ---
        # --- POST: FEC file generation ---

        # Parser les dates optionnelles / Parse optional dates
        debut = None
        fin = None
        debut_str = request.POST.get("debut", "").strip()
        fin_str = request.POST.get("fin", "").strip()
        try:
            if debut_str:
                debut = date_type.fromisoformat(debut_str)
            if fin_str:
                fin = date_type.fromisoformat(fin_str)
        except ValueError:
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Format de date invalide."),
                },
                status=400,
            )

        # Filtrer les clotures journalieres / Filter daily closures
        clotures = ClotureCaisse.objects.filter(
            niveau=ClotureCaisse.JOURNALIERE
        ).order_by("datetime_cloture")
        if debut:
            clotures = clotures.filter(datetime_cloture__date__gte=debut)
        if fin:
            clotures = clotures.filter(datetime_cloture__date__lte=fin)

        if not clotures.exists():
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "warning",
                    "msg_content": _(
                        "Aucune cloture journaliere trouvee pour la periode."
                    ),
                },
                status=404,
            )

        schema = connection.schema_name
        contenu_fec, nom_fichier, avertissements = generer_fec(clotures, schema)

        response = HttpResponse(
            contenu_fec, content_type="text/tab-separated-values; charset=utf-8"
        )
        response["Content-Disposition"] = f'attachment; filename="{nom_fichier}"'
        return response

    # ----------------------------------------------------------------------- #
    #  Export CSV comptable — multi-profils (Sage, EBP, Dolibarr, etc.)       #
    #  CSV accounting export — multi-profile (Sage, EBP, Dolibarr, etc.)      #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["get", "post"],
        url_path="export-csv-comptable",
        url_name="export_csv_comptable",
    )
    def export_csv_comptable(self, request):
        """
        GET /laboutik/caisse/export-csv-comptable/
        Affiche le formulaire avec dates debut/fin + choix de profil.
        / Shows the form with optional start/end dates + profile choice.

        POST /laboutik/caisse/export-csv-comptable/
        Genere et telecharge le fichier CSV comptable.
        / Generates and downloads the accounting CSV file.

        LOCALISATION : laboutik/views.py
        """
        from datetime import date as date_type

        from django.db import connection
        from django.http import HttpResponse

        from laboutik.csv_comptable import generer_csv_comptable
        from laboutik.models import ClotureCaisse
        from laboutik.profils_csv import PROFILS

        if request.method == "GET":
            return render(
                request,
                "admin/cloture/export_csv_comptable_form.html",
                {
                    "form_action_url": request.path,
                    "profils": PROFILS,
                },
            )

        # --- POST : generation du fichier CSV comptable ---
        # --- POST: accounting CSV file generation ---

        # Valider le profil choisi / Validate the chosen profile
        profil_nom = request.POST.get("profil", "").strip()
        if profil_nom not in PROFILS:
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Profil inconnu. Choix : %(profils)s")
                    % {
                        "profils": ", ".join(PROFILS.keys()),
                    },
                },
                status=400,
            )

        # Parser les dates optionnelles / Parse optional dates
        debut = None
        fin = None
        debut_str = request.POST.get("debut", "").strip()
        fin_str = request.POST.get("fin", "").strip()
        try:
            if debut_str:
                debut = date_type.fromisoformat(debut_str)
            if fin_str:
                fin = date_type.fromisoformat(fin_str)
        except ValueError:
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Format de date invalide."),
                },
                status=400,
            )

        # Filtrer les clotures journalieres / Filter daily closures
        clotures = ClotureCaisse.objects.filter(
            niveau=ClotureCaisse.JOURNALIERE
        ).order_by("datetime_cloture")
        if debut:
            clotures = clotures.filter(datetime_cloture__date__gte=debut)
        if fin:
            clotures = clotures.filter(datetime_cloture__date__lte=fin)

        if not clotures.exists():
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "warning",
                    "msg_content": _(
                        "Aucune cloture journaliere trouvee pour la periode."
                    ),
                },
                status=404,
            )

        schema = connection.schema_name
        contenu_bytes, nom_fichier, avertissements = generer_csv_comptable(
            clotures, profil_nom, schema
        )

        profil = PROFILS[profil_nom]
        content_type = "text/csv; charset=" + profil["encodage"]
        response = HttpResponse(contenu_bytes, content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{nom_fichier}"'
        return response

    # ----------------------------------------------------------------------- #
    #  Charger le plan comptable par defaut (ajoute ce qui manque)             #
    #  Load the default chart of accounts (adds what is missing)               #
    # ----------------------------------------------------------------------- #

    # ----------------------------------------------------------------------- #
    #  Fond de caisse — lecture et modification du montant initial              #
    #  Cash float — read and update initial drawer amount                      #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["get", "post"],
        url_path="fond-de-caisse",
        url_name="fond_de_caisse",
    )
    def fond_de_caisse(self, request):
        """
        GET /laboutik/caisse/fond-de-caisse/
        Affiche le montant actuel du fond de caisse.
        / Shows the current cash float amount.

        POST /laboutik/caisse/fond-de-caisse/
        Met a jour le montant du fond de caisse.
        Le montant est recu en euros (decimal) et converti en centimes.
        / Updates the cash float amount.
        Amount is received in euros (decimal) and converted to cents.

        LOCALISATION : laboutik/views.py
        """
        config = LaboutikConfiguration.get_solo()

        if request.method == "POST":
            # Validation via serializer DRF (conversion euros → centimes incluse)
            # / Validation via DRF serializer (euros → cents conversion included)
            from laboutik.serializers import FondDeCaisseSerializer

            serializer = FondDeCaisseSerializer(data=request.POST)
            if not serializer.is_valid():
                premiere_erreur = list(serializer.errors.values())[0][0]
                return render(
                    request,
                    "laboutik/partial/hx_messages.html",
                    {
                        "msg_type": "warning",
                        "msg_content": str(premiere_erreur),
                    },
                    status=400,
                )

            montant_centimes = serializer.validated_data["montant_euros"]

            # Trace du changement de fond de caisse avant modification
            # / Record cash float change before modification
            uuid_pv = request.POST.get("uuid_pv") or request.GET.get("uuid_pv")
            point_de_vente_pour_historique = None
            if uuid_pv:
                point_de_vente_pour_historique = PointDeVente.objects.filter(
                    uuid=uuid_pv
                ).first()

            HistoriqueFondDeCaisse.objects.create(
                ancien_montant=config.fond_de_caisse,
                nouveau_montant=montant_centimes,
                operateur=_operateur_de_la_caisse(request),
                point_de_vente=point_de_vente_pour_historique,
            )

            config.fond_de_caisse = montant_centimes
            # save() sans update_fields : django-solo gere l'insert-or-update.
            # update_fields peut echouer si le singleton n'existe pas encore.
            # / save() without update_fields: django-solo handles insert-or-update.
            config.save()

            logger.info(
                f"Fond de caisse mis a jour : {montant_centimes} centimes "
                f"par {request.user}"
            )

        # GET ou POST reussi : afficher le formulaire avec le montant actuel
        # / GET or successful POST: show the form with current amount
        # Propager les params ventes pour le bouton retour
        # / Propagate sales params for the back button
        uuid_pv = request.GET.get("uuid_pv", request.POST.get("uuid_pv", ""))
        type_app = request.GET.get("type_app", request.POST.get("type_app", ""))
        params_ventes = _construire_params_ventes(uuid_pv, type_app)

        context = {
            "montant_actuel_a_la_francaise": euros_a_la_francaise(config.fond_de_caisse),
            "montant_actuel_centimes": config.fond_de_caisse,
            "message_succes": request.method == "POST",
            "params_ventes": params_ventes,
        }
        return render(request, "laboutik/partial/hx_fond_de_caisse.html", context)

    # ----------------------------------------------------------------------- #
    #  Sortie de caisse — retrait especes avec ventilation par coupure          #
    #  Cash withdrawal — cash removal with denomination breakdown              #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["get"],
        url_path="sortie-de-caisse",
        url_name="sortie_de_caisse",
    )
    def sortie_de_caisse(self, request):
        """
        GET /laboutik/caisse/sortie-de-caisse/
        Affiche le formulaire de sortie de caisse (ventilation par coupure).
        / Shows the cash withdrawal form (denomination breakdown).

        LOCALISATION : laboutik/views.py
        """
        # Recuperer le PV depuis le query param (le menu Ventes le passe)
        # / Get PV from query param (Sales menu passes it)
        uuid_pv = request.GET.get("uuid_pv", "")
        type_app = request.GET.get("type_app", "")
        params_ventes = _construire_params_ventes(uuid_pv, type_app)

        # Le tiroir du service en cours : la section « caisse especes » du rapport des
        # ventes unique (la meme que le ticket X et la J), mise en forme par
        # `comptabilite/presentation.py`. Il commence a la fin de la derniere J, meme
        # sans vente depuis (`_section_du_tiroir_du_service_en_cours`).
        # / The current service drawer: the "caisse especes" section of the single
        #   report, formatted by the shared presentation.
        section_du_tiroir = _section_du_tiroir_du_service_en_cours()
        lignes_du_tiroir_a_l_ecran = _lignes_du_tiroir_pour_l_ecran(section_du_tiroir)
        fond_de_caisse_centimes = section_du_tiroir["fond_de_caisse_en_centimes"]
        solde_total_centimes = section_du_tiroir["solde_theorique_en_centimes"]
        # Les especes du service, nettes : tout ce qui est entre et sorti du tiroir
        # depuis la derniere J. Le controle JS du formulaire refuse de sortir plus que
        # fond + especes nettes (= le solde) et previent si la sortie entame le fond.
        # / The service's net cash: the JS check compares withdrawals to it.
        especes_nettes_du_service_centimes = (
            solde_total_centimes - fond_de_caisse_centimes
        )

        context = {
            "uuid_pv": uuid_pv,
            # type_app est renvoye en champ cache par le formulaire,
            # pour que creer_sortie_de_caisse puisse reconstruire params_ventes.
            # / Sent back as a hidden field so creer_sortie_de_caisse can rebuild params_ventes.
            "type_app": type_app,
            "coupures": _COUPURES_POUR_TEMPLATE,
            "coupures_paires": _COUPURES_PAIRES_POUR_TEMPLATE,
            "params_ventes": params_ventes,
            # Données pour l'avertissement JS, indicatives : `creer_sortie_de_caisse`
            # ne compare pas la sortie au solde du tiroir.
            # / Data for the JS warning, indicative: the server does not compare the
            # withdrawal with the drawer balance.
            "fond_de_caisse_centimes": fond_de_caisse_centimes,
            "especes_nettes_du_service_centimes": especes_nettes_du_service_centimes,
            # Les lignes du tiroir, deja ecrites par la presentation partagee.
            # / The drawer lines, already written by the shared presentation.
            "lignes_du_tiroir": lignes_du_tiroir_a_l_ecran,
        }
        return render(request, "laboutik/partial/hx_sortie_de_caisse.html", context)

    @action(
        detail=False,
        methods=["post"],
        url_path="creer-sortie-de-caisse",
        url_name="creer_sortie_de_caisse",
    )
    def creer_sortie_de_caisse(self, request):
        """
        POST /laboutik/caisse/creer-sortie-de-caisse/
        Cree une SortieCaisse avec ventilation JSON.
        Le total est recalcule cote serveur (ne jamais faire confiance au JS).
        / Creates a SortieCaisse with JSON denomination breakdown.
        Total is recalculated server-side (never trust JS).

        LOCALISATION : laboutik/views.py
        """
        # URL de retour vers le formulaire de sortie de caisse, conservant uuid_pv
        # et type_app. Le responsable est dans la session.
        # Calcule en debut de vue pour etre disponible dans tous les renders d'erreur.
        # / Back URL to the cash withdrawal form, preserving uuid_pv and type_app.
        # Computed early to be available in all error renders.
        uuid_pv_brut = request.POST.get("uuid_pv", "")
        type_app_brut = request.POST.get("type_app", "")
        params_ventes = _construire_params_ventes(uuid_pv_brut, type_app_brut)
        back_url_form = reverse("laboutik-caisse-sortie_de_caisse")
        if params_ventes:
            back_url_form = f"{back_url_form}?{params_ventes}"

        # Validation du PV et de la note via serializer DRF
        # / Validate POS and note via DRF serializer
        from laboutik.serializers import SortieDeCaisseSerializer

        serializer = SortieDeCaisseSerializer(data=request.POST)
        if not serializer.is_valid():
            premiere_erreur = list(serializer.errors.values())[0][0]
            return render(
                request,
                "laboutik/partial/hx_alerte_ventes_zone.html",
                {
                    "msg_type": "warning",
                    "msg_content": str(premiere_erreur),
                    "back_url": back_url_form,
                },
                status=400,
            )

        uuid_pv = serializer.validated_data["uuid_pv"]
        note = serializer.validated_data.get("note", "").strip()

        # Recuperer le point de vente
        # / Get the point of sale
        try:
            point_de_vente = PointDeVente.objects.get(uuid=uuid_pv)
        except PointDeVente.DoesNotExist:
            return render(
                request,
                "laboutik/partial/hx_alerte_ventes_zone.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Point de vente introuvable"),
                    "back_url": back_url_form,
                },
                status=404,
            )

        # Lire les quantites par coupure et recalculer le total cote serveur
        # / Read quantities per denomination and recalculate total server-side
        ventilation = {}
        montant_total_centimes = 0

        for coupure_centimes, _label in COUPURES_CENTIMES:
            cle_post = f"coupure_{coupure_centimes}"
            quantite_brute = request.POST.get(cle_post, "0")

            try:
                quantite = int(quantite_brute)
            except (ValueError, TypeError):
                quantite = 0

            if quantite < 0:
                quantite = 0

            if quantite > 0:
                ventilation[str(coupure_centimes)] = quantite
                montant_total_centimes += coupure_centimes * quantite

        # Verifier qu'il y a au moins une coupure
        # / Check that at least one denomination is present
        if montant_total_centimes <= 0:
            return render(
                request,
                "laboutik/partial/hx_alerte_ventes_zone.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Aucune coupure saisie"),
                    "back_url": back_url_form,
                },
                status=400,
            )

        # Creer la sortie de caisse
        # / Create the cash withdrawal
        SortieCaisse.objects.create(
            point_de_vente=point_de_vente,
            operateur=_operateur_de_la_caisse(request),
            montant_total=montant_total_centimes,
            ventilation=ventilation,
            note=note,
        )

        logger.info(
            f"Sortie de caisse : {montant_total_centimes} centimes "
            f"depuis PV {point_de_vente.name} par {request.user}"
        )

        # params_ventes est deja calcule en debut de vue pour les renders d'erreur ;
        # on le reutilise tel quel pour le bouton retour de l'ecran de succes.
        # / params_ventes is already computed at the top of the view for error renders;
        # we reuse it as-is for the success screen back button.
        montant_a_la_francaise = euros_a_la_francaise(montant_total_centimes)
        return render(
            request,
            "laboutik/partial/hx_sortie_succes.html",
            {
                "montant_a_la_francaise": montant_a_la_francaise,
                "params_ventes": params_ventes,
            },
        )

    # ----------------------------------------------------------------------- #
    #  Menu Ventes — Ticket X + liste des ventes                               #
    #  Sales menu — Ticket X + sales list                                      #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["get"],
        url_path="recap-en-cours",
        url_name="recap_en_cours",
    )
    def recap_en_cours(self, request):
        """
        GET /laboutik/caisse/recap-en-cours/?vue=detail_articles|par_moyen
        L'ecran « Ventes » du service en cours (lecture seule, rien n'est stocke),
        dans la forme de la maquette (chiffres du haut, mini-tableaux, historiques).
        / The current service "Sales" screen (read-only), in the mock-up's layout.

        LOCALISATION : laboutik/views.py

        FLUX :
        1. Debut du service : `_calculer_datetime_ouverture_service` (fin de la
           derniere J). None : « aucune vente depuis la derniere cloture » ; le
           bouton de cloture reste propose s'il reste une addition ouverte ou une
           vente en pause (pour pouvoir les abandonner).
        2. Chaque chiffre est lu dans le rapport des ventes unique
           (`RapportDesVentes(debut, maintenant, mode=MODE_SERVICE)`), comme le
           rapport temps reel de l'admin : meme periode, meme perimetre (toutes
           origines). Seules les sections dont l'ecran a besoin sont calculees.
        3. Un historique ouvert en bas de l'ecran (cible HTMX « detail-contenu ») :
           seul son tableau est rendu (`_ventes_historique_recap.html`).
           ?vue=detail_articles : historique de vente par article ;
           ?vue=par_moyen : synthese par moyen de paiement.
           L'historique de commande vient de `liste_ventes`.
        4. Rend hx_recap_en_cours.html. Le rapport complet (marge, operateurs,
           habitus, annexe...) reste dans l'admin.
        / Every figure is read in the single sales report, same period and scope as
          the admin's real-time report; a history fragment renders only its table.
        """
        datetime_ouverture = _calculer_datetime_ouverture_service()
        vue = request.GET.get("vue", "")

        # Si aucune vente depuis la derniere cloture, afficher un message
        # / If no sales since last closure, show a message
        # Les ventes en pause s'affichent meme sans vente depuis la derniere cloture
        # (partial/_ventes_en_pause.html). / Paused sales show even with no sale yet.
        if datetime_ouverture is None:
            ventes_en_pause_du_lieu = ventes_en_pause()
            # Sans vente reglee, le bouton de cloture reste utile seulement s'il y a
            # quelque chose a ABANDONNER : une addition de table sans part payee, ou
            # une vente en pause. « Clôturer et abandonner » les annule alors sans
            # creer de J. Une addition avec une part payee (table ou comptoir) n'est
            # jamais abandonnee : elle ne fait pas apparaitre le bouton.
            # / With no settled sale, the closure button only shows when something can
            #   be given up: a table bill without a paid part, or a paused sale.
            une_table_sans_part_payee = False
            for addition_de_table in additions_de_tables_non_encaissees():
                if addition_de_table["deja_paye_centimes"] == 0:
                    une_table_sans_part_payee = True
            il_reste_des_ventes_ouvertes = bool(
                une_table_sans_part_payee or ventes_en_pause_du_lieu
            )
            context = {
                "aucune_vente": True,
                "il_reste_des_ventes_ouvertes": il_reste_des_ventes_ouvertes,
                "vue": vue,
                "ventes_en_pause": ventes_en_pause_du_lieu,
                "additions_partagees": _additions_partagees_pour_l_ecran_ventes(request),
            }
            return _rendre_vue_ventes(
                request, "laboutik/partial/hx_recap_en_cours.html", context
            )

        datetime_fin = dj_timezone.now()
        rapport_du_service = RapportDesVentes(
            datetime_ouverture, datetime_fin, mode=MODE_SERVICE
        )
        section_chiffre_affaires = rapport_du_service.section_chiffre_affaires()

        context = {
            "aucune_vente": False,
            "vue": vue,
            "datetime_ouverture": datetime_ouverture,
            "datetime_fin": datetime_fin,
            "ventes_en_pause": ventes_en_pause(),
            "additions_partagees": _additions_partagees_pour_l_ecran_ventes(request),
        }

        # L'ecran complet : chiffres du haut et mini-tableaux. Un historique ouvert
        # en bas de l'ecran (cible « detail-contenu ») n'en a pas besoin.
        # / The full screen: top figures and summary tables; not for a history fragment.
        est_un_fragment_historique = (
            request.htmx and request.htmx.target == "detail-contenu"
        )
        if not est_un_fragment_historique:
            context.update(
                _contexte_des_chiffres_du_recap(
                    section_en_tete=rapport_du_service.section_en_tete(),
                    section_chiffre_affaires=section_chiffre_affaires,
                    section_caisse_especes=rapport_du_service.section_caisse_especes(),
                    section_offerts=rapport_du_service.section_offerts(),
                    section_points=rapport_du_service.section_points(),
                    chiffre_affaires_par_point_de_vente=(
                        rapport_du_service.chiffre_affaires_par_point_de_vente()
                    ),
                )
            )

        # Les donnees de l'historique demande.
        # / The requested history's data.
        if vue == "detail_articles":
            context["categories_du_detail"] = _categories_du_detail_des_ventes(
                section_chiffre_affaires, rapport_du_service.section_detail()
            )
        elif vue == "par_moyen":
            context["synthese_par_moyen"] = _synthese_par_moyen(
                section_chiffre_affaires, rapport_du_service.section_annexe()
            )

        return _rendre_vue_ventes(
            request, "laboutik/partial/hx_recap_en_cours.html", context
        )

    @action(
        detail=False, methods=["get"], url_path="liste-ventes", url_name="liste_ventes"
    )
    def liste_ventes(self, request):
        """
        GET /laboutik/caisse/liste-ventes/?pv=uuid&moyen=CA&avant=<numero>
        Liste paginee des ventes du service en cours : une ligne par `Vente`.
        Pagination HTMX avec scroll infini (hx-trigger="revealed").
        / Paginated list of the current service's sales: one row per sale.

        LOCALISATION : laboutik/views.py

        FLUX :
        1. Debut du service : `_calculer_datetime_ouverture_service` (None : aucune
           vente en cours).
        2. Les ventes reglees depuis ce debut, faites sur un point de vente du lieu
           (caisse, tireuse), toutes natures ; filtres point de vente et moyen (un
           reglement de ce moyen).
        3. 20 ventes, la plus recente d'abord. La suite (`?avant=<numero>`) lit les
           ventes de numero plus petit que la derniere affichee : une vente encaissee
           pendant le defilement ne decale pas les pages. Chaque ligne est ecrite par
           `lignes_de_la_liste_des_ventes`.
        4. Rend hx_liste_ventes.html (page complete, liste seule ou lignes suivantes).
        / Settled sales on a point of sale since the service start; 20 at a time,
          the next ones by number (`avant`).
        """
        datetime_ouverture = _calculer_datetime_ouverture_service()

        if datetime_ouverture is None:
            context = {
                "aucune_vente": True,
                "lignes_de_la_liste": [],
                "premiere_page": True,
                "a_page_suivante": False,
            }
            return _rendre_vue_ventes(
                request, "laboutik/partial/hx_liste_ventes.html", context
            )

        # Les ventes du service : reglees depuis le debut du service, faites sur un
        # point de vente du lieu (caisse ou tireuse). Une vente en ligne n'a pas de
        # point de vente : elle n'est pas ici. Toutes les natures sont montrees
        # (vente, avoir, correction, carte videe) : ce sont toutes les operations
        # numerotees de ces points de vente.
        # / The service's sales: settled since the service start, made on a point of
        #   sale of the venue. Every nature is shown.
        ventes_du_service = Vente.objects.filter(
            statut=Vente.Statut.REGLEE,
            datetime_encaissement__gte=datetime_ouverture,
            point_de_vente__isnull=False,
        )

        # Les filtres. Un point de vente qui n'est pas un uuid ne garde aucune vente.
        # / Filters. A point of sale that is not a uuid keeps no sale.
        filtre_pv = request.GET.get("pv") or ""
        filtre_moyen = request.GET.get("moyen") or ""

        if filtre_pv:
            try:
                uuid_du_point_de_vente_filtre = uuid_module.UUID(filtre_pv)
                ventes_du_service = ventes_du_service.filter(
                    point_de_vente__uuid=uuid_du_point_de_vente_filtre
                )
            except ValueError:
                ventes_du_service = ventes_du_service.none()

        # Le filtre par moyen garde les ventes qui ont AU MOINS UN REGLEMENT de ce
        # moyen. Le moyen ecrit sur une ligne d'article ne compte pas : une ligne
        # corrigee porte le nouveau moyen, alors que sa vente a ete reglee avec
        # l'ancien (la vente CORRECTION porte le nouveau).
        # / The method filter keeps sales with AT LEAST ONE PAYMENT of that method;
        #   the line's method never counts.
        if filtre_moyen:
            un_reglement_de_ce_moyen = Reglement.objects.filter(
                vente_id=OuterRef("uuid"),
                moyen=filtre_moyen,
            )
            ventes_du_service = ventes_du_service.filter(
                Exists(un_reglement_de_ce_moyen)
            )

        # La suite de la liste : les ventes de numero plus petit que la derniere
        # deja affichee. Un numero illisible donne la premiere page.
        # / The rest of the list: sales numbered below the last one shown.
        numero_de_la_derniere_vente_affichee = None
        try:
            numero_de_la_derniere_vente_affichee = int(request.GET.get("avant", ""))
        except (ValueError, TypeError):
            numero_de_la_derniere_vente_affichee = None
        premiere_page = numero_de_la_derniere_vente_affichee is None
        if not premiere_page:
            ventes_du_service = ventes_du_service.filter(
                numero__lt=numero_de_la_derniere_vente_affichee
            )

        # La plus recente d'abord : le numero suit l'ordre des encaissements.
        # Reglements et point de vente precharges, nombre d'articles annote : le
        # nombre de requetes ne depend pas du nombre de ventes.
        # Le nombre d'articles : la somme des quantites, une pesee ou un tirage comptant
        # pour UN article, un article d'ecart d'encaissement pour zero
        # (`quantite_en_nombre_d_articles`, la regle du rapport, lue depuis la vente par
        # le chemin « articles__ »).
        # / Most recent first; prefetched and annotated: constant query count. A
        # weighing or a pour counts as ONE item, a gap as zero (the report's rule).
        nombre_d_articles_d_une_ligne = quantite_en_nombre_d_articles("articles__")
        ventes_triees = (
            ventes_du_service.select_related("point_de_vente")
            .prefetch_related("reglements")
            .annotate(quantite_d_articles=Sum(nombre_d_articles_d_une_ligne))
            .order_by("-numero")
        )
        ventes_de_la_page = list(ventes_triees[:NOMBRE_DE_VENTES_PAR_PAGE])

        numero_de_la_derniere_vente_de_la_page = None
        a_page_suivante = False
        if ventes_de_la_page:
            numero_de_la_derniere_vente_de_la_page = ventes_de_la_page[-1].numero
            a_page_suivante = ventes_du_service.filter(
                numero__lt=numero_de_la_derniere_vente_de_la_page
            ).exists()
        lignes_de_la_liste = lignes_de_la_liste_des_ventes(ventes_de_la_page)

        # Liste des PV pour le filtre (select)
        # / POS list for the filter (select)
        points_de_vente = (
            PointDeVente.objects.filter(
                hidden=False,
            )
            .order_by("poid_liste")
            .values("uuid", "name")
        )

        context = {
            "aucune_vente": False,
            "lignes_de_la_liste": lignes_de_la_liste,
            "premiere_page": premiere_page,
            "a_page_suivante": a_page_suivante,
            "numero_de_la_derniere_vente_de_la_page": (
                numero_de_la_derniere_vente_de_la_page
            ),
            "filtre_pv": filtre_pv,
            "filtre_moyen": filtre_moyen,
            "points_de_vente": list(points_de_vente),
            # Les moyens du comptoir par leur nom unique (`nom_du_moyen_de_paiement`) ;
            # les moyens cashless et hors argent par un mot de famille, plus court
            # que le libelle de `PaymentMethod`.
            # / Counter methods by their single name; cashless and non-money methods
            #   by a short family word.
            "moyens_paiement": [
                {
                    "code": PaymentMethod.CASH,
                    "label": nom_du_moyen_de_paiement(PaymentMethod.CASH),
                },
                {
                    "code": PaymentMethod.CC,
                    "label": nom_du_moyen_de_paiement(PaymentMethod.CC),
                },
                {
                    "code": PaymentMethod.CHEQUE,
                    "label": nom_du_moyen_de_paiement(PaymentMethod.CHEQUE),
                },
                {"code": PaymentMethod.LOCAL_EURO, "label": _("Cashless")},
                {"code": PaymentMethod.LOCAL_GIFT, "label": _("Cadeau")},
                {
                    "code": PaymentMethod.NON_MONETAIRE,
                    "label": nom_d_une_monnaie_de_points_introuvable(),
                },
            ],
        }
        return _rendre_vue_ventes(
            request, "laboutik/partial/hx_liste_ventes.html", context
        )

    @action(
        detail=False,
        methods=["get"],
        url_path=r"detail-vente/(?P<uuid_vente>[^/.]+)",
        url_name="detail_vente",
    )
    def detail_vente(self, request, uuid_vente=None):
        """
        GET /laboutik/caisse/detail-vente/<uuid de la vente>/
        Detail d'une vente : ses articles, ses reglements, sa vente liee, son statut.
        / Sale detail: its items, payments, linked sale and status.

        LOCALISATION : laboutik/views.py

        FLUX :
        1. La vente, par son uuid (404 si l'adresse n'est pas un uuid ou si la vente
           n'existe pas). Une vente en attente s'affiche aussi, avec son statut.
        2. Le contexte : `_contexte_du_detail_d_une_vente` (articles, reglements,
           boutons « Corriger », ventes liees et derivees).
        3. Rend hx_detail_vente.html.
        / Sale by uuid; context built by `_contexte_du_detail_d_une_vente`.
        """
        contexte_vente_introuvable = {
            "msg_type": "warning",
            "msg_content": _("Vente introuvable"),
            "selector_bt_retour": "#messages",
        }

        # Valider le format UUID avant la requete
        # / Validate UUID format before the query
        try:
            uuid_de_la_vente = uuid_module.UUID(str(uuid_vente))
        except (ValueError, AttributeError):
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                contexte_vente_introuvable,
                status=404,
            )

        # Les reglements des ventes derivees sont precharges : les boutons
        # « Corriger » lisent les reglements nets (la vente et ses corrections).
        # / Derived sales' payments are prefetched: the buttons read the net payments.
        vente = (
            Vente.objects.select_related("point_de_vente", "vente_liee")
            .prefetch_related(
                "ventes_derivees", "ventes_derivees__reglements", "reglements"
            )
            .filter(uuid=uuid_de_la_vente)
            .first()
        )
        if vente is None:
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                contexte_vente_introuvable,
                status=404,
            )

        context = _contexte_du_detail_d_une_vente(vente)
        return _rendre_vue_ventes(
            request, "laboutik/partial/hx_detail_vente.html", context
        )


# --------------------------------------------------------------------------- #
#  Fonctions utilitaires — Menu Ventes                                         #
#  Utility functions — Sales Menu                                              #
# --------------------------------------------------------------------------- #


# Les seuls anciens moyens qu'une correction peut changer : l'argent compte au
# comptoir. Liste POSITIVE : un moyen ajoute un jour a `PaymentMethod` n'est pas
# corrigeable tant qu'il n'est pas ajoute ici.
# / The only old methods a correction may change. A POSITIVE list: a new
#   PaymentMethod is not correctable until it is added here.
MOYENS_CORRIGEABLES_A_LA_CAISSE = (
    PaymentMethod.CASH,
    PaymentMethod.CC,
    PaymentMethod.CHEQUE,
)

# Les seules natures de vente dont un moyen se corrige : une vente, et un avoir de
# caisse rendu en especes (ex. un retour de consigne). Un vidage de carte rend de
# l'argent qui sort du registre de la carte, et une correction ne se corrige pas
# elle-meme. Liste POSITIVE, comme les moyens.
# / The only sale natures whose method can be corrected: a sale and a register
#   credit note. A card emptying or a correction is refused. A POSITIVE list.
NATURES_DE_VENTE_CORRIGEABLES = (
    Vente.Nature.VENTE,
    Vente.Nature.AVOIR,
)


def montant_net_du_moyen_dans_la_vente(vente, code_du_moyen):
    """
    L'argent encore reglé par ce moyen sur la vente, en centimes : la somme des
    reglements de ce moyen, sur la vente ET sur ses ventes CORRECTION.
    / The money still paid with this method on the sale, in cents: the sale's payments
    of this method plus those of its CORRECTION sales.

    LOCALISATION : laboutik/views.py

    La regle du net est celle de `reglements_nets_de_la_vente`
    (laboutik/affichage_des_ventes.py) : elle n'est pas recopiee ici. Exemple : une
    vente de 10,50 € en especes, corrigee en CB, vaut 0 en especes et 1050 en CB. Les
    lignes d'article ne sont jamais lues : une ligne peut porter plusieurs moyens, ou
    aucun.
    / The net rule is `reglements_nets_de_la_vente`'s; the item lines are never read.

    LU PAR : `raison_du_refus_de_correction`, `_contexte_du_detail_d_une_vente`,
    `PaiementViewSet.formulaire_correction` et `PaiementViewSet.corriger_moyen_paiement`.
    / Read by the refusal rules, the detail screen, the form and the route.

    :param vente: la `Vente` d'origine
    :param code_du_moyen: le code `PaymentMethod` (ex. "CA")
    :return: int, en centimes (0 si le moyen n'a plus d'argent sur la vente)
    """
    montant_net_du_moyen = 0
    for reglement_net in reglements_nets_de_la_vente(vente, {}):
        if reglement_net["moyen"] == code_du_moyen:
            montant_net_du_moyen += reglement_net["montant"]
    return montant_net_du_moyen


def raison_du_refus_de_correction(vente, moyen_corrige):
    """
    Dit pourquoi le moyen `moyen_corrige` de cette vente ne peut pas etre corrige, ou
    None si la correction est possible.
    / Tells why this sale's `moyen_corrige` method cannot be corrected, or None.

    LOCALISATION : laboutik/views.py

    Les regles, dans l'ordre :
    1. Un paiement cashless (NFC) est lie a des transactions fedow_core : le changer
       casserait le registre.
    2. Une vente hors argent (offerte, en points ou en temps) n'a rien encaisse : la
       « corriger » ferait apparaitre de l'argent jamais recu.
    3. Seuls les moyens de `MOYENS_CORRIGEABLES_A_LA_CAISSE` se corrigent (especes,
       CB, cheque).
    4. Seule une vente reglee (elle a un numero) se corrige : une ligne sans vente
       n'a pas de vente d'origine, une vente en attente n'a rien encaisse.
    5. Seules les natures de `NATURES_DE_VENTE_CORRIGEABLES` se corrigent (vente,
       avoir) : un vidage de carte ou une correction, non.
    6. Seule une vente faite a la caisse (`origine` LABOUTIK) se corrige : une vente
       en ligne a ses propres regles (Stripe, remboursements).
    7. Une vente couverte par une cloture journaliere est figee.
    8. Le moyen doit avoir encore de l'argent sur la vente : son net (reglements de
       la vente et de ses ventes CORRECTION, `montant_net_du_moyen_dans_la_vente`)
       n'est pas nul. C'est aussi la garde contre un deuxieme envoi du meme
       formulaire : apres la premiere correction, le net de l'ancien moyen vaut 0.
       Une vente offerte ou en points n'a pas d'especes, de CB ni de cheque : elle
       est refusee ici.
    / Rules: not cashless, not non-money, cash/card/cheque only, settled sale only,
      sale or credit note only, register sale only, not covered by a daily closure,
      non-zero net for the method (also the guard against a second submission).

    FLUX : appelee par `PaiementViewSet.corriger_moyen_paiement` (GARDE 1, sous le
    verrou de la vente), par `PaiementViewSet.formulaire_correction` et par
    `_contexte_du_detail_d_une_vente` (un bouton « Corriger » par moyen pour lequel
    elle rend None).
    / Called by the correction route (guard 1, under lock), the form and the detail.

    :param vente: la `Vente` d'origine, ou None (ligne ecrite sans vente)
    :param moyen_corrige: le code du moyen a corriger (ex. "CA")
    :return: le message de refus (texte traduisible), ou None
    """
    if moyen_corrige in MOYENS_CASHLESS:
        return _("Les paiements cashless ne peuvent pas etre modifies")

    if moyen_corrige in MOYENS_HORS_ARGENT:
        return _(
            "Une vente hors argent (offerte, en points ou en temps) "
            "ne peut pas être corrigée en paiement"
        )

    if moyen_corrige not in MOYENS_CORRIGEABLES_A_LA_CAISSE:
        return _(
            "Seul un paiement en espèces, par carte bancaire ou par chèque "
            "peut être corrigé."
        )

    vente_reglee = vente is not None and vente.numero is not None
    if not vente_reglee:
        return _("Seule une vente réglée peut être corrigée.")

    if vente.nature not in NATURES_DE_VENTE_CORRIGEABLES:
        return _("Seule une vente ou un avoir peut être corrigé.")

    if vente.origine != SaleOrigin.LABOUTIK:
        return _("Seule une vente faite à la caisse peut être corrigée.")

    if vente_couverte_par_cloture(vente):
        return _("Cette vente est couverte par une cloture. Modification interdite.")

    if montant_net_du_moyen_dans_la_vente(vente, moyen_corrige) == 0:
        return _(
            "Il ne reste rien à corriger pour le moyen « %(moyen)s » sur cette "
            "vente : elle vient peut-être d'être corrigée. Rouvrez la vente pour "
            "voir ses règlements."
        ) % {"moyen": nom_du_moyen_de_paiement(moyen_corrige)}

    return None


def _calculer_datetime_ouverture_service():
    """
    Calcule le debut du service en cours.
    / Computes the start of the current service.

    LOCALISATION : laboutik/views.py

    Le service couvre TOUTES les origines (caisse, en ligne, tireuse...), comme la J
    qui le cloturera.
    - Le lieu a une cloture journaliere unique (J) : le service commence a la fin
      de la derniere J (la J suivante commencera la aussi). Le service est en cours
      s'il y a une vente reglee depuis cette fin, OU une part recue sur une addition
      encore ouverte qu'aucune J n'a comptee (CHANTIER 10 §5.2). Sinon : None.
    - Le lieu n'a aucune J : le plus ancien entre l'heure de la premiere LIGNE
      D'ARTICLE des ventes reglees du lieu (toutes origines) et la premiere part
      recue sur une addition encore ouverte ; None s'il n'y a ni l'une ni l'autre.
      Une ligne est ecrite quelques millisecondes AVANT l'encaissement de sa vente :
      partir de la ligne (et non de `datetime_encaissement`) garde la premiere vente
      visible pour les ecrans qui lisent encore les lignes par leur heure
      (`liste_ventes`, rapport temps reel).
    Les appelants (ticket X, recapitulatif, sortie de caisse, rapport temps reel,
    liste des ventes) lisent None comme « aucune vente en cours ».
    / Every origin. With a J: the end of the last J, or None without a settled sale
      nor a part waiting for a J since. Without any J: the oldest of the first item
      line of the settled sales and the first waiting part, or None.
    """
    # La cloture est globale au lieu (pas par point de vente).
    # / The closure is global to the venue (not per point of sale).
    derniere_cloture_journaliere = ClotureCaisseUnique.derniere_journaliere()

    maintenant = dj_timezone.now()

    if derniere_cloture_journaliere is not None:
        fin_de_la_derniere_j = derniere_cloture_journaliere.datetime_fin
        une_vente_reglee_depuis_la_j = Vente.objects.filter(
            statut=Vente.Statut.REGLEE,
            datetime_encaissement__gte=fin_de_la_derniere_j,
        ).exists()
        if une_vente_reglee_depuis_la_j:
            return fin_de_la_derniere_j
        if existe_une_avance_non_cloturee(maintenant):
            return fin_de_la_derniere_j
        return None

    heure_de_la_premiere_ligne_reglee = LigneArticle.objects.filter(
        vente__statut=Vente.Statut.REGLEE,
    ).aggregate(premiere_heure=Min("datetime"))["premiere_heure"]
    heure_de_la_premiere_avance = heure_de_la_premiere_avance_non_cloturee(maintenant)

    heures_connues = []
    if heure_de_la_premiere_ligne_reglee is not None:
        heures_connues.append(heure_de_la_premiere_ligne_reglee)
    if heure_de_la_premiere_avance is not None:
        heures_connues.append(heure_de_la_premiere_avance)
    aucune_vente_ni_avance = len(heures_connues) == 0
    if aucune_vente_ni_avance:
        return None
    return min(heures_connues)


# --------------------------------------------------------------------------- #
#  Une vente a l'ecran : liste et detail des ventes de la caisse               #
#  A sale on screen: register sales list and detail                            #
# --------------------------------------------------------------------------- #

# Le nombre de ventes d'une page de la liste (la suite arrive au defilement).
# / Number of sales per list page (the rest arrives on scroll).
NOMBRE_DE_VENTES_PAR_PAGE = 20


def vente_imprimable_a_la_caisse(vente):
    """
    Dit si le ticket de cette vente s'imprime a la caisse : une vente ou un avoir,
    reglee, faite sur un point de vente du lieu. Une correction ou un vidage de
    carte n'ont pas de ticket client ; une vente en ligne non plus (ni point de
    vente, ni imprimante a elle).
    / Whether this sale's receipt prints at the register: a settled sale or credit
    note made on a point of sale.

    LOCALISATION : laboutik/views.py

    APPELE PAR : `_contexte_du_detail_d_une_vente` (bouton « Ré-imprimer ») et
    `PaiementViewSet.imprimer_ticket` (refus) : la meme regle.

    :param vente: la `Vente`
    :return: bool
    """
    nature_avec_ticket = vente.nature in (Vente.Nature.VENTE, Vente.Nature.AVOIR)
    return (
        vente.statut == Vente.Statut.REGLEE
        and nature_avec_ticket
        and vente.point_de_vente_id is not None
    )


# Libelle d'un reglement de la caisse pour l'ecran de succes. Tout ce qui n'est pas
# especes, CB, cheque ou offert a ete paye par la carte du client (monnaie locale,
# cadeau, federee...).
# / Success screen label of a register payment; anything else is the customer card.
LIBELLES_DES_REGLEMENTS_POUR_LE_SUCCES = {
    PaymentMethod.CASH: PAYMENT_METHOD_TRANSLATIONS["espece"],
    PaymentMethod.CC: PAYMENT_METHOD_TRANSLATIONS["carte_bancaire"],
    PaymentMethod.CHEQUE: PAYMENT_METHOD_TRANSLATIONS["CH"],
    PaymentMethod.FREE: PAYMENT_METHOD_TRANSLATIONS["gift"],
}


def _libelle_du_paiement_par_carte_et_complement(uuid_de_la_vente):
    """
    Le libelle d'un paiement carte TiBillet complete par un autre moyen, comme celui
    du paiement mixte : « paiement mixte (carte TiBillet 10,00 € · espèce 2,00 €) ».
    / Label of a card payment completed with another method, like the split payment.

    LOCALISATION : laboutik/views.py

    Les montants sont lus dans les reglements de la vente, deja reglee : ce sont
    exactement les sommes encaissees. Les reglements d'un meme moyen sont additionnes
    (deux cartes, ou plusieurs monnaies d'une carte = « carte TiBillet »).

    Appelee par / Called by : _executer_paiement_complementaire() (les deux ecrans
    de succes du complement).

    :param uuid_de_la_vente: uuid (str) de la vente reglee, ou ""
    :return: str, ou "" si la vente est introuvable
    """
    if not uuid_de_la_vente:
        return ""

    montants_par_libelle = {}
    for reglement in Reglement.objects.filter(vente_id=uuid_de_la_vente):
        libelle_du_reglement = LIBELLES_DES_REGLEMENTS_POUR_LE_SUCCES.get(
            reglement.moyen, _("carte TiBillet")
        )
        montant_deja_vu = montants_par_libelle.get(libelle_du_reglement, 0)
        montants_par_libelle[libelle_du_reglement] = montant_deja_vu + reglement.montant

    parts_du_paiement = []
    for libelle_du_reglement, montant_en_centimes in montants_par_libelle.items():
        parts_du_paiement.append(
            f"{libelle_du_reglement} {euros_a_la_francaise(montant_en_centimes)}"
        )
    if not parts_du_paiement:
        return ""
    return f"{PAYMENT_METHOD_TRANSLATIONS['mix']} ({' · '.join(parts_du_paiement)})"


def _uuid_de_la_vente_du_paiement(uuid_transaction):
    """
    L'uuid (texte) de la vente reglee d'un paiement de caisse, pour le bouton
    « Imprimer » de l'ecran de fin de paiement ; "" si elle n'existe pas (rien a
    imprimer).
    / The settled sale's uuid of a register payment, for the success screen's print
    button; "" if none.

    LOCALISATION : laboutik/views.py

    La caisse ouvre la vente d'un paiement avec l'identifiant du paiement comme
    cle d'idempotence (`ouvrir_vente(..., idempotency_key=str(uuid_transaction))`,
    tous les chemins de paiement de la caisse). On la retrouve par cette cle : les
    ecrans de fin de paiement sont rendus par huit chemins, qui ne gardent pas tous
    la vente sous la main.
    / The register opens a payment's sale with the payment id as idempotency key:
    the sale is found by that key.

    :param uuid_transaction: l'identifiant du paiement (uuid ou texte)
    :return: texte
    """
    vente_du_paiement = (
        Vente.objects.filter(
            idempotency_key=str(uuid_transaction),
            statut=Vente.Statut.REGLEE,
        )
        .only("uuid")
        .first()
    )
    if vente_du_paiement is None:
        return ""
    return str(vente_du_paiement.uuid)


def _identifiant_de_la_zone_de_correction(vente, code_du_moyen):
    """
    L'identifiant HTML de la zone du formulaire de correction d'un moyen d'une vente :
    `correction-zone-<uuid de la vente>-<code du moyen>`. Une zone par moyen
    corrigeable : le bouton du detail y charge le formulaire, et les refus de la
    route y sont rendus (`HX-Retarget`).
    / The HTML id of a sale method's correction form zone (one zone per method).

    LOCALISATION : laboutik/views.py
    LU PAR : `_contexte_du_detail_d_une_vente` (gabarit hx_detail_vente.html) et
    `_refus_de_correction`.
    """
    return f"correction-zone-{vente.uuid}-{code_du_moyen}"


def _refus_de_correction(request, message, vente=None, code_du_moyen="", status=400):
    """
    La reponse d'un refus de correction : le message, rendu dans la zone du
    formulaire de ce moyen (`_identifiant_de_la_zone_de_correction`). Le formulaire
    vise le detail entier (re-rendu apres une correction reussie) : sans
    `HX-Retarget`, un refus effacerait le detail.
    Une zone n'existe que pour une vente connue et un moyen corrigeable
    (`MOYENS_CORRIGEABLES_A_LA_CAISSE`) : sans vente (ligne introuvable, ou ecrite
    sans vente) ou pour un autre moyen (cashless, POST forge), le message est rendu
    sans cible. L'ecran du detail ne propose jamais ces cas.
    / A correction refusal, rendered in the method's form zone (HX-Retarget). Without
    a sale or for a non-correctable method there is no zone: no retarget.

    LOCALISATION : laboutik/views.py

    :param message: le texte du refus (traduit)
    :param vente: la `Vente` d'origine, ou None
    :param code_du_moyen: le moyen corrige (code `PaymentMethod`)
    :param status: le code HTTP (400 par defaut, 404 pour une ligne introuvable)
    :return: HttpResponse
    """
    reponse = render(
        request,
        "laboutik/partial/hx_messages.html",
        {"msg_type": "warning", "msg_content": message},
        status=status,
    )
    la_zone_existe = (
        vente is not None and code_du_moyen in MOYENS_CORRIGEABLES_A_LA_CAISSE
    )
    if la_zone_existe:
        identifiant_de_la_zone = _identifiant_de_la_zone_de_correction(
            vente, code_du_moyen
        )
        reponse["HX-Retarget"] = f"#{identifiant_de_la_zone}"
        reponse["HX-Reswap"] = "innerHTML"
    return reponse


def _contexte_du_detail_d_une_vente(vente):
    """
    Le contexte de l'ecran du detail d'une vente (`hx_detail_vente.html`).
    / The context of a sale's detail screen.

    LOCALISATION : laboutik/views.py

    FLUX :
    1. Les articles : `articles_de_la_vente_pour_l_affichage` (un article paye avec
       deux moyens reste UN article, quantite reelle).
    2. Les reglements : `reglements_pour_l_affichage` (moyen, monnaie, montant).
    3. Un bouton « Corriger » par moyen corrigeable (especes, CB, cheque) qui a
       encore de l'argent sur la vente, lu dans les REGLEMENTS nets (la vente et ses
       ventes CORRECTION), si `raison_du_refus_de_correction` l'accepte (seule
       source du refus, partagee avec la route). Le bouton transmet une ligne de la
       vente (pour retrouver la vente) et le moyen corrige. Une vente deja corrigee
       a donc un bouton pour son nouveau moyen : on peut corriger une correction
       erronee. Une vente sans article (une correction) n'a pas de bouton.
    4. La vente liee (origine d'un avoir ou d'une correction) et les ventes qui en
       derivent (« Corrigée par la vente n° X »), avec leur lien.
    APPELE PAR : `CaisseViewSet.detail_vente` et `PaiementViewSet.corriger_moyen_paiement`
    (le detail est re-rendu apres une correction).
    / Items, payments, one Correct button per current correctable method, linked and
    derived sales. Called by the detail screen and after a correction.

    :param vente: la `Vente` (lue avec `point_de_vente`, `vente_liee` et
        `ventes_derivees`)
    :return: dict de contexte
    """
    lignes_de_la_vente = list(
        LigneArticle.objects.filter(vente=vente)
        .select_related(
            "pricesold__productsold__product__stock_inventaire",
            "pricesold__productsold__event",
            "pricesold__price",
        )
        .order_by("datetime", "pk")
    )
    reglements_de_la_vente = list(vente.reglements.all())

    # L'unite des montants, puis les articles et les reglements a afficher.
    # / The amount unit, then the items and payments to display.
    nom_par_uuid_de_monnaie = noms_des_monnaies_des_ventes([vente])
    nom_de_l_unite = nom_de_l_unite_de_la_vente(vente, nom_par_uuid_de_monnaie)
    articles_affiches = articles_de_la_vente_pour_l_affichage(
        lignes_de_la_vente, nom_de_l_unite
    )
    reglements_affiches = reglements_pour_l_affichage(
        reglements_de_la_vente, nom_par_uuid_de_monnaie, nom_de_l_unite
    )

    # Le total de la vente : la somme des nets vendus de ses articles (une vente en
    # attente n'a pas encore ses totaux stockes).
    # / The sale total: the sum of its items' net totals.
    total_de_la_vente = 0
    for article_affiche in articles_affiches:
        total_de_la_vente += article_affiche["total"]

    # Un bouton « Corriger » par moyen corrigeable qui a encore de l'argent sur la
    # vente (reglements nets). Le bouton porte une ligne de la vente : la route s'en
    # sert seulement pour retrouver la vente.
    # / One "Correct" button per correctable method with a non-zero net. The button
    # carries one line of the sale, only used to find the sale.
    boutons_de_correction = []
    la_vente_a_des_articles = len(lignes_de_la_vente) > 0
    if la_vente_a_des_articles:
        une_ligne_de_la_vente = lignes_de_la_vente[0]
        for moyen_corrigeable in MOYENS_CORRIGEABLES_A_LA_CAISSE:
            if raison_du_refus_de_correction(vente, moyen_corrigeable) is not None:
                continue
            boutons_de_correction.append(
                {
                    "ligne_uuid": str(une_ligne_de_la_vente.uuid),
                    "ancien_moyen": moyen_corrigeable,
                    "libelle_du_moyen": nom_du_moyen_de_paiement(moyen_corrigeable),
                    "identifiant_de_la_zone": _identifiant_de_la_zone_de_correction(
                        vente, moyen_corrigeable
                    ),
                }
            )

    # La vente d'origine d'un avoir ou d'une correction, et les ventes qui derivent
    # de celle-ci (prechargees). Une vente derivee pas encore reglee n'a pas de
    # numero : elle n'est pas montree.
    # / The original sale, and the settled sales derived from this one.
    vente_liee = None
    if vente.vente_liee is not None:
        vente_liee = {
            "uuid": vente.vente_liee.uuid,
            "numero": vente.vente_liee.numero,
            "badge_de_la_nature": badge_de_la_nature_d_une_vente(
                vente.vente_liee.nature
            ),
        }
    ventes_derivees = []
    ventes_derivees_prechargees = vente.ventes_derivees.all()
    for vente_derivee in ventes_derivees_prechargees:
        if vente_derivee.numero is None:
            continue
        ventes_derivees.append(
            {
                "uuid": vente_derivee.uuid,
                "nature": vente_derivee.nature,
                "badge_de_la_nature": badge_de_la_nature_d_une_vente(
                    vente_derivee.nature
                ),
                "phrase": phrase_d_une_vente_derivee(vente_derivee),
            }
        )

    heure_de_la_vente = vente.datetime_encaissement or vente.datetime_creation
    heure_locale_de_la_vente = heure_de_la_vente.astimezone(
        Configuration.get_solo().get_tzinfo()
    )

    nom_pv = ""
    if vente.point_de_vente is not None:
        nom_pv = vente.point_de_vente.name

    return {
        "vente": vente,
        "vente_imprimable": vente_imprimable_a_la_caisse(vente),
        "statut_de_la_vente": vente.get_statut_display(),
        "badge_de_la_nature": badge_de_la_nature_d_une_vente(vente.nature),
        "date_et_heure": heure_locale_de_la_vente.strftime("%d/%m/%Y %H:%M"),
        "nom_pv": nom_pv,
        "articles": articles_affiches,
        "reglements": reglements_affiches,
        "total_a_la_francaise": montant_a_la_francaise_dans_l_unite(
            total_de_la_vente, nom_de_l_unite
        ),
        "boutons_de_correction": boutons_de_correction,
        "vente_liee": vente_liee,
        "ventes_derivees": ventes_derivees,
    }


def _contexte_de_l_ecran_du_z(cloture):
    """
    Le contexte de l'ecran du Z (`hx_cloture_rapport.html`) : l'essentiel du rapport
    stocke dans la J, mis en forme par `comptabilite/presentation.py`.
    / The Z screen context: the essential sections of the J's stored report.

    LOCALISATION : laboutik/views.py

    L'ecran montre le chiffre d'affaires, les encaissements par moyen (argent et
    cashless : le total « Carte bancaire » se compare au ticket du terminal de
    paiement), le tiroir (caisse especes), les additions restees ouvertes et la
    phrase de reconciliation. Aucun lien vers l'admin ni aucun telechargement : ils
    sont reserves a l'admin. Aucune regle
    d'affichage n'est recopiee ici : les sections viennent telles quelles de
    `sections_pour_affichage`.
    / Revenue, collections by method, cash drawer, reconciliation sentence. No admin
      link nor download. No display rule is copied here.

    :param cloture: la `comptabilite.ClotureCaisse` (J) creee par le bouton
    :return: dict de contexte
    """
    sections_par_cle = {}
    sections_du_rapport = sections_pour_affichage(cloture.rapport_json)
    for section in sections_du_rapport:
        sections_par_cle[section["cle"]] = section

    phrase_de_reconciliation = ""
    section_de_reconciliation = sections_par_cle.get("reconciliation")
    if section_de_reconciliation is not None:
        phrase_de_reconciliation = section_de_reconciliation["phrase"]

    return {
        "cloture": cloture,
        "chiffre_affaires_ttc_a_la_francaise": euros_a_la_francaise(
            cloture.total_general
        ),
        "section_chiffre_affaires": sections_par_cle.get("chiffre_affaires"),
        "section_encaissements": sections_par_cle.get("encaissements"),
        "section_caisse_especes": sections_par_cle.get("caisse_especes"),
        # Absente (None) quand il ne reste ni addition ouverte ni vente en pause, ou
        # pour un Z ancien : la presentation ne la construit pas.
        # / Absent (None) when no open bill nor paused sale, or for an old Z.
        "section_additions_ouvertes": sections_par_cle.get("additions_ouvertes"),
        "phrase_de_reconciliation": phrase_de_reconciliation,
    }


def _ticket_z_avec_sa_trace(cloture, operateur):
    """
    Le ticket Z d'une cloture, pret pour `imprimer_async`, avec ses metadonnees de
    tracabilite : type CLOT, uuid de la J, operateur.
    / A closure's Z ticket, ready for imprimer_async, with its tracking metadata.

    LOCALISATION : laboutik/views.py

    APPELEE PAR : `CaisseViewSet.cloturer` (premiere impression) et
    `CaisseViewSet.imprimer_duplicata_z` (re-impression).
    La tache d'impression lit `impression_meta` : elle ecrit l'`ImpressionLog` lie a
    la J et marque DUPLICATA toute impression apres la premiere (LNE exigence 9).
    / The print task reads impression_meta: it logs the print and marks DUPLICATE.

    :param cloture: la `comptabilite.ClotureCaisse`
    :param operateur: l'utilisateur connecte, ou None
    :return: dict du ticket (`formatter_ticket_cloture`) + `impression_meta`
    """
    ticket_z_data = formatter_ticket_cloture(cloture)
    if operateur is not None:
        cle_de_l_operateur = str(operateur.pk)
    else:
        cle_de_l_operateur = None
    ticket_z_data["impression_meta"] = {
        "uuid_transaction": None,
        "cloture_uuid": str(cloture.uuid),
        "type_justificatif": ImpressionLog.CLOTURE,
        "operateur_pk": cle_de_l_operateur,
        "format_emission": "P",
    }
    return ticket_z_data


def _contexte_des_chiffres_du_recap(
    section_en_tete,
    section_chiffre_affaires,
    section_caisse_especes,
    section_offerts,
    section_points,
    chiffre_affaires_par_point_de_vente,
):
    """
    Le contexte de l'ecran « Ventes » (`hx_recap_en_cours.html`) : les chiffres du
    haut et les mini-tableaux, en textes prets a afficher. Chaque nombre est LU dans
    une section du rapport des ventes unique, jamais recalcule ici ; les montants
    sont ecrits par `euros_a_la_francaise`, les quantites par la presentation
    partagee (kg / L pour une pesee ou un tirage).
    / The Sales screen context: every number is READ in a section of the single
    sales report, never recomputed here; written by the shared formatters.

    LOCALISATION : laboutik/views.py

    D'OU VIENT CHAQUE CHIFFRE (comptabilite/rapport.py) :
    - Total : chiffre d'affaires TTC (`section_chiffre_affaires`) ;
    - nombre de ventes : `section_en_tete` (toutes les operations numerotees) ;
    - TVA (chiffres du haut et tableau) : `par_taux` du chiffre d'affaires ;
    - fond de caisse, mouvements et solde : `section_caisse_especes`, ecrite par
      `lignes_du_tiroir` (comme le ticket X et l'admin) ;
    - par moyen de paiement : `par_moyen` du chiffre d'affaires, dans l'ordre
      unique des moyens (`codes_des_moyens_dans_l_ordre`) ; ses lignes
      recomposent le Total ;
    - par point de vente : `chiffre_affaires_par_point_de_vente()` ;
    - offerts : `section_offerts` (bouton OFFRIR, valeur catalogue), avec
      « dont offert en partie » (`dont_offert_en_partie`) ;
    - non monetaire : `section_points` (en points ou en temps, jamais en euros).

    :return: dict de contexte
    """
    # Les taux de TVA, du plus petit au plus grand (« 5.50 » avant « 20.00 » : tries
    # comme des nombres, jamais comme des textes).
    # / VAT rates from smallest to largest, sorted as numbers.
    par_taux = section_chiffre_affaires["par_taux"]
    taux_tries = sorted(par_taux.keys(), key=Decimal)
    lignes_de_tva = []
    for taux_en_texte in taux_tries:
        ligne_du_taux = par_taux[taux_en_texte]
        lignes_de_tva.append(
            {
                "taux": f"{taux_en_texte.replace('.', ',')} %",
                "ht": euros_a_la_francaise(ligne_du_taux["total_ht_en_centimes"]),
                "tva": euros_a_la_francaise(ligne_du_taux["total_tva_en_centimes"]),
                "ttc": euros_a_la_francaise(ligne_du_taux["total_ttc_en_centimes"]),
            }
        )

    # Le tiroir : le fond en grand, puis les mouvements non nuls, puis le solde.
    # Les lignes sont signees (l'argent qui sort est negatif) et s'additionnent
    # en solde, comme sur le ticket X.
    # / The drawer: the float, then non-zero movements, then the balance (signed).
    lignes_signees_du_tiroir = lignes_du_tiroir(section_caisse_especes)
    ligne_du_fond = lignes_signees_du_tiroir[0]
    ligne_du_solde = lignes_signees_du_tiroir[-1]
    mouvements_du_tiroir = []
    for ligne_du_tiroir in lignes_signees_du_tiroir[1:-1]:
        if ligne_du_tiroir["montant_en_centimes"] != 0:
            mouvements_du_tiroir.append(
                {
                    "libelle": ligne_du_tiroir["libelle"],
                    "montant": euros_a_la_francaise(
                        ligne_du_tiroir["montant_en_centimes"]
                    ),
                }
            )

    # Par moyen de paiement : le chiffre d'affaires de chaque moyen.
    # / By payment method: each method's revenue.
    par_moyen = section_chiffre_affaires["par_moyen"]
    lignes_par_moyen = []
    for code_du_moyen in codes_des_moyens_dans_l_ordre(par_moyen):
        ligne_du_moyen = par_moyen[code_du_moyen]
        lignes_par_moyen.append(
            {
                "libelle": ligne_du_moyen["libelle"],
                "montant": euros_a_la_francaise(ligne_du_moyen["total_en_centimes"]),
            }
        )

    # Par point de vente : le plus gros d'abord, les ventes sans point de vente
    # (en ligne, admin) a la fin.
    # / By point of sale: biggest first, sales without a point of sale last.
    lignes_par_point_de_vente = []
    ligne_sans_point_de_vente = None
    # Tri par (montant decroissant, nom, cle) : un tuple se trie element par element.
    # / Sort by (decreasing amount, name, key): a tuple sorts item by item.
    criteres_de_tri_des_points_de_vente = []
    for cle_du_point_de_vente, ligne_du_point_de_vente in (
        chiffre_affaires_par_point_de_vente.items()
    ):
        criteres_de_tri_des_points_de_vente.append(
            (
                -ligne_du_point_de_vente["total_ttc_en_centimes"],
                str(ligne_du_point_de_vente["nom"] or "").casefold(),
                cle_du_point_de_vente,
            )
        )
    criteres_de_tri_des_points_de_vente.sort()
    for _montant, _nom, cle_du_point_de_vente in criteres_de_tri_des_points_de_vente:
        ligne_du_point_de_vente = chiffre_affaires_par_point_de_vente[cle_du_point_de_vente]
        ligne_pour_l_ecran = {
            "nom": ligne_du_point_de_vente["nom"],
            "montant": euros_a_la_francaise(
                ligne_du_point_de_vente["total_ttc_en_centimes"]
            ),
            "sans_point_de_vente": cle_du_point_de_vente == CLE_SANS_POINT_DE_VENTE,
        }
        if ligne_pour_l_ecran["sans_point_de_vente"]:
            ligne_sans_point_de_vente = ligne_pour_l_ecran
        else:
            lignes_par_point_de_vente.append(ligne_pour_l_ecran)
    if ligne_sans_point_de_vente is not None:
        lignes_par_point_de_vente.append(ligne_sans_point_de_vente)

    # Offerts (hors argent) : par produit, par nom. Une pesee offerte garde son
    # unite (« 0,350 kg »).
    # / Gifted items by product name; a weighing keeps its unit.
    lignes_des_offerts = []
    for ligne_du_produit in _valeurs_triees_par_nom(section_offerts["par_produit"]):
        lignes_des_offerts.append(
            {
                "nom": ligne_du_produit["nom"],
                "quantite": _quantite_a_afficher(
                    ligne_du_produit["quantite"], ligne_du_produit.get("unite", "")
                ),
                "valeur": euros_a_la_francaise(
                    ligne_du_produit["valeur_catalogue_en_centimes"]
                ),
            }
        )

    # « Dont offert en partie » (« Offrir le reste ») : meme mention que le Z de
    # l'admin et les tickets. La quantite est celle des articles entiers, la valeur
    # celle reellement offerte. None quand aucun article n'est offert en partie.
    # / "Of which partly offered": same mention as the admin Z and tickets.
    offert_en_partie = None
    totaux_offerts_en_partie = section_offerts["dont_offert_en_partie"]
    valeur_offerte_en_partie = totaux_offerts_en_partie["valeur_catalogue_en_centimes"]
    if valeur_offerte_en_partie:
        offert_en_partie = {
            "quantite": _quantite_a_afficher(totaux_offerts_en_partie["quantite"], ""),
            "valeur": euros_a_la_francaise(valeur_offerte_en_partie),
        }

    # Non monetaire : les ventes en points ou en temps, par monnaie, dans leur unite.
    # / Points or time sales by currency, in their unit.
    lignes_non_monetaires = []
    for ligne_de_la_monnaie in _valeurs_triees_par_nom(section_points):
        lignes_non_monetaires.append(
            {
                "nom": ligne_de_la_monnaie["nom"],
                "total": montant_a_la_francaise_dans_l_unite(
                    ligne_de_la_monnaie["total_en_centiemes"], ligne_de_la_monnaie["nom"]
                ),
            }
        )

    return {
        "total_a_la_francaise": euros_a_la_francaise(
            section_chiffre_affaires["total_ttc_en_centimes"]
        ),
        "nombre_de_ventes": section_en_tete["nombre_de_ventes"],
        "lignes_de_tva": lignes_de_tva,
        "fond_de_caisse_a_la_francaise": euros_a_la_francaise(
            ligne_du_fond["montant_en_centimes"]
        ),
        "mouvements_du_tiroir": mouvements_du_tiroir,
        "solde_du_tiroir_a_la_francaise": euros_a_la_francaise(
            ligne_du_solde["montant_en_centimes"]
        ),
        "lignes_par_moyen": lignes_par_moyen,
        "lignes_par_point_de_vente": lignes_par_point_de_vente,
        "lignes_des_offerts": lignes_des_offerts,
        "offert_en_partie": offert_en_partie,
        "lignes_non_monetaires": lignes_non_monetaires,
    }


def _valeurs_triees_par_nom(dictionnaire_du_rapport):
    """
    Les valeurs d'un dictionnaire du rapport, triees par leur « nom » (sans tenir
    compte des majuscules), puis par leur cle : deux lignes de meme nom gardent
    toujours le meme ordre.
    / A report dict's values sorted by name, then by key (stable order).

    LOCALISATION : laboutik/views.py
    """
    # Un tuple (nom, cle) se trie element par element.
    # / A (name, key) tuple sorts item by item.
    criteres_de_tri = []
    for cle, valeur in dictionnaire_du_rapport.items():
        criteres_de_tri.append((str(valeur.get("nom") or "").casefold(), cle))
    criteres_de_tri.sort()

    valeurs_triees = []
    for _nom, cle in criteres_de_tri:
        valeurs_triees.append(dictionnaire_du_rapport[cle])
    return valeurs_triees


def _quantite_a_afficher(quantite_en_texte, unite):
    """
    Une quantite du rapport, ecrite par la presentation partagee : en kg ou en
    litres pour une pesee ou un tirage (« 0,350 kg », Q-H4), sinon un nombre sans
    zeros inutiles (« 3 »).
    / A report quantity: kg / L for a weighing or a pour, otherwise a plain number.

    LOCALISATION : laboutik/views.py
    """
    if unite:
        return quantite_au_poids_a_la_francaise(quantite_en_texte, unite)
    return quantite_lisible(quantite_en_texte)


def _categories_du_detail_des_ventes(section_chiffre_affaires, section_detail):
    """
    L'historique de vente par article : les categories (nom et total TTC, lus dans
    `par_categorie` du chiffre d'affaires), et sous chacune ses produits (lus dans
    `ventes_par_produit` du detail). Les lignes d'une categorie additionnent son
    total : les deux sont lus sur les memes articles du chiffre d'affaires.
    / Sales history by item: categories (name and total from the revenue) and their
    products (from the detail); both read on the same revenue items.

    LOCALISATION : laboutik/views.py

    :return: liste de {"nom", "total", "articles": [{"nom", "quantite", "total"}]}
    """
    articles_par_categorie = {}
    for ligne_du_produit in _valeurs_triees_par_nom(section_detail["ventes_par_produit"]):
        cle_de_la_categorie = ligne_du_produit["categorie"]
        if cle_de_la_categorie not in articles_par_categorie:
            articles_par_categorie[cle_de_la_categorie] = []
        articles_par_categorie[cle_de_la_categorie].append(
            {
                "nom": ligne_du_produit["nom"],
                "quantite": _quantite_a_afficher(
                    ligne_du_produit["quantite"], ligne_du_produit.get("unite", "")
                ),
                "total": euros_a_la_francaise(ligne_du_produit["total_ttc_en_centimes"]),
            }
        )

    # Les categories par nom ; la cle d'une categorie relie ses produits.
    # / Categories by name; a category's key links its products.
    par_categorie = section_chiffre_affaires["par_categorie"]
    criteres_de_tri_des_categories = []
    for cle_de_la_categorie, categorie in par_categorie.items():
        criteres_de_tri_des_categories.append(
            (str(categorie.get("nom") or "").casefold(), cle_de_la_categorie)
        )
    criteres_de_tri_des_categories.sort()

    categories_du_detail = []
    for _nom, cle_de_la_categorie in criteres_de_tri_des_categories:
        categorie = par_categorie[cle_de_la_categorie]
        categories_du_detail.append(
            {
                "nom": categorie["nom"],
                "total": euros_a_la_francaise(categorie["total_ttc_en_centimes"]),
                "articles": articles_par_categorie.get(cle_de_la_categorie, []),
            }
        )
    return categories_du_detail


def _synthese_par_moyen(section_chiffre_affaires, section_annexe):
    """
    La synthese par moyen de paiement : un tableau croise « type x moyen ».
    Deux types, chacun lu tel quel dans le rapport :
    - « Chiffre d'affaires » : `par_moyen` du chiffre d'affaires (ventes, billets,
      adhesions, avoirs deduits), total = chiffre d'affaires TTC ;
    - « Recharges » : les recharges encaissees par moyen (annexe), total = leur
      total.
    Les colonnes : chaque moyen present dans l'un des deux, dans l'ordre unique des
    moyens. Une case sans montant vaut 0,00 € (rien n'a ete encaisse).
    / Cross table "type x method": revenue by method and top-ups by method, both
    read as is in the report; columns in the single method order.

    LOCALISATION : laboutik/views.py

    :return: {"colonnes": [libelles], "lignes": [{"type", "montants", "total"}]}
    """
    par_moyen_du_chiffre_d_affaires = section_chiffre_affaires["par_moyen"]
    recharges_encaissees = section_annexe["recharges_et_cartes"]["recharges_encaissees"]
    par_moyen_des_recharges = recharges_encaissees["par_moyen"]

    # Les moyens des deux types reunis, avec leur libelle.
    # / Both types' methods together, with their label.
    moyens_presents = {}
    for par_moyen in [par_moyen_du_chiffre_d_affaires, par_moyen_des_recharges]:
        for code_du_moyen, ligne_du_moyen in par_moyen.items():
            moyens_presents[code_du_moyen] = ligne_du_moyen
    codes_dans_l_ordre = codes_des_moyens_dans_l_ordre(moyens_presents)

    colonnes = []
    for code_du_moyen in codes_dans_l_ordre:
        colonnes.append(moyens_presents[code_du_moyen]["libelle"])

    types_de_la_synthese = [
        (
            _("Chiffre d'affaires"),
            par_moyen_du_chiffre_d_affaires,
            section_chiffre_affaires["total_ttc_en_centimes"],
        ),
        (
            _("Recharges"),
            par_moyen_des_recharges,
            recharges_encaissees["total_en_centimes"],
        ),
    ]
    lignes = []
    for nom_du_type, par_moyen_du_type, total_du_type in types_de_la_synthese:
        montants = []
        for code_du_moyen in codes_dans_l_ordre:
            ligne_du_moyen = par_moyen_du_type.get(code_du_moyen)
            if ligne_du_moyen is None:
                montants.append(euros_a_la_francaise(0))
            else:
                montants.append(euros_a_la_francaise(ligne_du_moyen["total_en_centimes"]))
        lignes.append(
            {
                "type": nom_du_type,
                "montants": montants,
                "total": euros_a_la_francaise(total_du_type),
            }
        )
    return {"colonnes": colonnes, "lignes": lignes}


def _section_du_tiroir_du_service_en_cours():
    """
    La section « caisse especes » du tiroir en cours, toujours calculee par le
    rapport des ventes (`RapportDesVentes.section_caisse_especes`), jusqu'a
    maintenant.
    / The current cash drawer section, always computed by the sales report.

    LOCALISATION : laboutik/views.py

    LE DEBUT DU TIROIR :
    - le lieu a une J : la fin de la derniere J, MEME SANS VENTE depuis. Une sortie
      de caisse faite apres la J et avant la premiere vente compte donc tout de
      suite dans le solde (la J suivante la comptera aussi) ;
    - le lieu n'a aucune J : le debut du service (`_calculer_datetime_ouverture_service` :
      premiere vente reglee ou premiere part recue sur une addition ouverte) ; sans
      l'une ni l'autre, maintenant : le tiroir ne contient que le fond.
    / With a J: the end of the last J, even without a sale since (a withdrawal made
      before the first sale counts at once). Without a J: the service start, or now.

    :return: dict de la section (montants en centimes, signes comme dans le rapport)
    """
    maintenant = dj_timezone.now()
    derniere_cloture_journaliere = ClotureCaisseUnique.derniere_journaliere()
    if derniere_cloture_journaliere is not None:
        debut_du_tiroir = derniere_cloture_journaliere.datetime_fin
    else:
        debut_du_tiroir = _calculer_datetime_ouverture_service()
        if debut_du_tiroir is None:
            debut_du_tiroir = maintenant
    return RapportDesVentes(
        debut_du_tiroir, maintenant, mode=MODE_SERVICE
    ).section_caisse_especes()


def _lignes_du_tiroir_pour_l_ecran(section_du_tiroir):
    """
    Les lignes du tiroir pour l'ecran de sortie de caisse, ecrites par la
    presentation partagee (`comptabilite/presentation.py` `lignes_du_tiroir`) :
    fond, especes recues, especes rendues, corrections, sorties, solde theorique,
    montants signes (l'argent qui sort est negatif), comme le ticket X.
    / The drawer lines for the cash withdrawal screen, written by the shared
      presentation, signed like the X ticket.

    LOCALISATION : laboutik/views.py

    :param section_du_tiroir: dict de la section « caisse especes »
    :return: liste de {"libelle", "montant"} (textes)
    """
    lignes_signees_du_tiroir = lignes_du_tiroir(section_du_tiroir)
    lignes_pour_l_ecran = []
    for ligne_du_tiroir in lignes_signees_du_tiroir:
        lignes_pour_l_ecran.append(
            {
                "libelle": ligne_du_tiroir["libelle"],
                "montant": euros_a_la_francaise(ligne_du_tiroir["montant_en_centimes"]),
            }
        )
    return lignes_pour_l_ecran


def _additions_partagees_pour_l_ecran_ventes(request):
    """
    Les partages commences au comptoir, avec l'adresse de leur bouton « Reprendre ».
    / Started counter sharings, with their "Resume" button address.

    LOCALISATION : laboutik/views.py

    « Reprendre » ouvre la caisse du point de vente de l'addition avec
    ?partage=<uuid de la vente> : point_de_vente() rouvre alors sa page de partage.
    type_app vient de l'ecran Ventes (son URL). Le responsable vient de la session.

    Appelee par / Called by : recap_en_cours(), VentesEnPauseViewSet.supprimer()

    :return: liste de services_addition_partagee.additions_partagees_en_cours, chaque
             dict augmente de « url_reprendre » (str, vide sans point de vente)
    """
    additions = additions_partagees_en_cours()
    for addition in additions:
        addition["url_reprendre"] = ""
        if addition["point_de_vente"] is None:
            continue
        parametres_de_la_caisse = urlencode(
            {
                "uuid_pv": str(addition["point_de_vente"].uuid),
                "type_app": request.GET.get("type_app", "unknown"),
                "partage": str(addition["vente"].uuid),
            }
        )
        addition["url_reprendre"] = (
            f"{reverse('laboutik-caisse-point_de_vente')}?{parametres_de_la_caisse}"
        )
    return additions


def _construire_params_ventes(uuid_pv, type_app):
    """
    Construit la query string a propager dans toutes les URLs des vues Ventes.
    / Builds the query string propagated in every Sales view URL.

    LOCALISATION : laboutik/views.py

    Les onglets Ventes font un hx-push-url avec "?vue=...&{{ params_ventes }}".
    Si un parametre manque ici, il disparait de l'URL du navigateur.
    On garde uuid_pv et type_app. Le responsable de caisse n'y est JAMAIS : il
    est dans la session (laboutik/session_caisse.py).
    Sans uuid_pv, on renvoie une chaine vide (pas de point de vente a propager).
    / Sales tabs push "?vue=...&{{ params_ventes }}" to the URL. The manager is
    never in it: it lives in the session.

    :param uuid_pv: UUID du point de vente courant (str, peut etre vide)
    :param type_app: type d'application cliente (str, peut etre vide)
    :return: "uuid_pv=...&type_app=..." ou ""
    """
    if not uuid_pv:
        return ""

    parametres_a_propager = {
        "uuid_pv": uuid_pv,
        "type_app": type_app,
    }
    return urlencode(parametres_a_propager)


def _construire_card_dict(responsable):
    """
    Construit le dict « card » des gabarits : le responsable de la caisse.
    / Builds the templates' "card" dict: the register manager.

    LOCALISATION : laboutik/views.py

    Le nom « card » vient de LaBoutik V1 (la carte primaire). Il ne contient
    plus aucun identifiant de carte : rien de secret ne part dans le HTML.
    / The name comes from V1. It no longer holds any card identifier.

    Clés :
    - name : nom du responsable ;
    - mode_gerant : la tuile OFFRIR, la clôture et les actions de gérant (le
      serveur revérifie dans cloturer()) ;
    - pvs_list : les points de vente visibles du responsable (menu, logo).

    :param responsable: ResponsableCaisse de la session
    :return: dict
    """
    points_de_vente_visibles = (
        responsable.points_de_vente.filter(hidden=False)
        .order_by("poid_liste")
        .values_list("uuid", "name", "poid_liste", "icon")
    )
    pvs_list = []
    for uuid, name, poid, icon in points_de_vente_visibles:
        pvs_list.append(
            {
                "uuid": str(uuid),
                "name": name,
                "poid_liste": poid,
                "icon": icon or "",
            }
        )

    return {
        "name": responsable.nom_affiche(),
        "mode_gerant": responsable.edit_mode,
        "pvs_list": pvs_list,
    }


def _construire_contexte_ventes(request):
    """
    Construit le contexte commun des vues Ventes (header + params retour).
    Les params uuid_pv et type_app sont propages dans les URLs HTMX
    pour que le bouton Retour et les onglets fonctionnent.
    / Builds common context for Sales views (header + return params).

    LOCALISATION : laboutik/views.py
    """
    uuid_pv = request.GET.get("uuid_pv", "")

    # Charger le PV pour le header, et le responsable depuis la session
    # / Load POS for the header, and the manager from the session
    pv_dict = {"id": uuid_pv, "name": "", "icon": "", "comportement": "D"}

    if uuid_pv:
        try:
            pv_obj = PointDeVente.objects.get(uuid=uuid_pv)
            pv_dict["name"] = pv_obj.name
            pv_dict["icon"] = pv_obj.icon or ""
            pv_dict["comportement"] = pv_obj.comportement
        except (PointDeVente.DoesNotExist, ValueError):
            pass

    card_dict = _construire_card_dict(responsable_de_la_session(request))

    # Params a propager dans toutes les URLs HTMX des vues Ventes
    # / Params to propagate in all HTMX URLs of Sales views
    type_app = request.GET.get("type_app", "")
    params_ventes = _construire_params_ventes(uuid_pv, type_app)

    # URL de retour vers l'interface POS
    # / Return URL to the POS interface
    url_retour_pv = reverse("laboutik-caisse-point_de_vente")
    if params_ventes:
        url_retour_pv += f"?{params_ventes}"

    laboutik_config = LaboutikConfiguration.get_solo()

    # state et stateJson : necessaires pour base.html (JS init)
    # Un state minimal suffit pour les vues Ventes (pas de NFC, pas de panier)
    # / state and stateJson: needed for base.html (JS init)
    # A minimal state is enough for Sales views (no NFC, no cart)
    state = _construire_state(user=request.user)

    return {
        "pv": pv_dict,
        "card": card_dict,
        "title": _("Ventes"),
        "hide_pv_name": True,
        "url_retour_pv": url_retour_pv,
        "params_ventes": params_ventes,
        "mode_ecole": laboutik_config.mode_ecole,
        "state": state,
        "stateJson": dumps(state),
    }


def _rendre_vue_ventes(request, template_partiel, context):
    """
    Rend une vue Ventes : page complete (body swap) ou partial (zone swap).
    Si la requete HTMX cible #ventes-zone, on rend juste le partial.
    Sinon (navigation depuis le burger menu), on rend la page complete
    avec le header et le wrapper ventes.html.
    / Renders a Sales view: full page (body swap) or partial (zone swap).
    If the HTMX request targets #ventes-zone, render just the partial.
    Otherwise (nav from burger menu), render full page with header.

    LOCALISATION : laboutik/views.py
    """
    # Ajouter le contexte header/retour commun
    # / Add common header/return context
    context_ventes = _construire_contexte_ventes(request)
    context.update(context_ventes)

    # Page complete seulement si :
    # - Pas de requete HTMX (acces direct via URL)
    # - OU target == "body" (navigation depuis burger menu)
    # Tout le reste (onglets, scroll infini, filtres) = partial seul.
    # / Full page only if:
    # - Not an HTMX request (direct URL access)
    # - OR target == "body" (navigation from burger menu)
    # Everything else (tabs, infinite scroll, filters) = partial only.
    # Le <body> a id="contenu" dans base.html — htmx envoie "contenu" pas "body".
    # On accepte les deux + l'acces direct sans HTMX.
    # / <body> has id="contenu" in base.html — htmx sends "contenu" not "body".
    # We accept both + direct URL access without HTMX.
    est_navigation_complete = (
        not hasattr(request, "htmx")
        or not request.htmx
        or request.htmx.target in ("body", "contenu")
    )

    if not est_navigation_complete:
        # Swap interne : juste le partial (onglets, pagination, detail)
        # / Internal swap: just the partial (tabs, pagination, detail)
        return render(request, template_partiel, context)
    else:
        # Navigation complete : page avec header + wrapper
        # / Full navigation: page with header + wrapper
        context["vue_partiel"] = template_partiel
        type_app = request.GET.get("type_app", "unknown")
        context["type_app"] = type_app
        return render(request, "laboutik/views/ventes.html", context)


# --------------------------------------------------------------------------- #
#  Fonctions utilitaires — paiement ORM (Phase 2)                             #
#  Utility functions — ORM payment (Phase 2)                                  #
# --------------------------------------------------------------------------- #

# Correspondance entre les codes de moyens de paiement de l'interface
# et les valeurs de l'enum PaymentMethod dans BaseBillet.
# Mapping between interface payment method codes and BaseBillet PaymentMethod enum.
MAPPING_CODES_PAIEMENT = {
    "carte_bancaire": PaymentMethod.CC,
    "CH": PaymentMethod.CHEQUE,
    "espece": PaymentMethod.CASH,
    "gift": PaymentMethod.FREE,
    "nfc": PaymentMethod.LOCAL_EURO,  # TLF = token local fiduciaire adossé à l'euro
}

# Ordre de priorité pour la cascade de débit NFC fiduciaire.
# Cadeau d'abord (offert au lieu), puis local (déjà encaissé à la recharge),
# puis fédéré (frais Stripe pour le lieu).
# Ordre fixe, pas configurable par tenant (décision brainstorming 2026-04-08).
# / Priority order for NFC fiduciary debit cascade.
# Gift first (free to venue), then local (already cashed at top-up),
# then federated (Stripe fees for venue).
# Fixed order, not configurable per tenant.
ORDRE_CASCADE_FIDUCIAIRE = [Asset.TNF, Asset.TLF, Asset.FED]

# Mapping catégorie d'Asset → PaymentMethod pour les LigneArticle.
# Permet aux rapports de distinguer les paiements cadeau (LG) des paiements
# monnaie locale (LE) dans le Ticket X et la clôture.
# On le lit par accès direct [categorie], jamais avec un repli : une catégorie
# absente du mapping ne doit pas être enregistrée en euros.
# / Asset category → PaymentMethod mapping for LigneArticle. Read with direct
#   access, never with a fallback: an unknown category must not become euros.
MAPPING_ASSET_CATEGORY_PAYMENT_METHOD = {
    Asset.TNF: PaymentMethod.LOCAL_GIFT,  # LG — cadeau
    Asset.TLF: PaymentMethod.LOCAL_EURO,  # LE — monnaie locale
    Asset.FED: PaymentMethod.STRIPE_FED,  # SF — monnaie fédérée du réseau (PAS de la monnaie locale)
    Asset.TIM: PaymentMethod.NON_MONETAIRE,  # NM — temps, pas de l'argent
    Asset.FID: PaymentMethod.NON_MONETAIRE,  # NM — fidélité, pas de l'argent
}


def _soldes_de_la_cascade_fiduciaire(wallet, assets_accessibles):
    """
    Les soldes qu'une carte peut dépenser en euros dans CE lieu, dans l'ordre de la
    cascade NFC.
    / The balances a card can spend in euros in THIS venue, in NFC cascade order.

    LOCALISATION : laboutik/views.py

    Pour chaque catégorie de ORDRE_CASCADE_FIDUCIAIRE (cadeau, local, fédéré), on
    prend la PREMIÈRE monnaie accessible au lieu (les siennes et celles de sa
    fédération), et on lit le solde du wallet dans cette monnaie. Seuls les soldes
    positifs sont gardés.
    Ce qui n'est donc JAMAIS compté : le temps et la fidélité (pas de l'argent), et la
    monnaie locale d'un lieu hors de la fédération (le lieu ne peut pas la dépenser).
    / For each category of the cascade, take the FIRST asset accessible to the venue
    and read the wallet balance. Never counted: time, loyalty, and the local currency
    of a venue outside the federation.

    Utilisée par / Used by : _payer_par_nfc (phase 1), payer_complementaire (carte 1
    et 2ᵉ carte), obtenir_solde_complet_carte (check carte, écran d'identification),
    _carte_pour_l_ecran_de_succes (solde total après la vente).
    Le paiement et l'affichage lisent donc le MÊME solde.

    :param wallet: Wallet de la carte
    :param assets_accessibles: QuerySet de AssetService.obtenir_assets_accessibles()
    :return: OrderedDict {Asset: solde en centimes (int > 0)}, dans l'ordre de la cascade
    """
    from collections import OrderedDict

    soldes_de_la_cascade = OrderedDict()
    for categorie_fiduciaire in ORDRE_CASCADE_FIDUCIAIRE:
        asset_pour_categorie = assets_accessibles.filter(
            category=categorie_fiduciaire,
        ).first()
        if asset_pour_categorie is None:
            continue
        solde_asset = WalletService.obtenir_solde(
            wallet=wallet, asset=asset_pour_categorie
        )
        if solde_asset > 0:
            soldes_de_la_cascade[asset_pour_categorie] = solde_asset
    return soldes_de_la_cascade


def _lire_cle_idempotence_paiement(donnees_post):
    """
    Lit la cle d'idempotence du paiement envoyee par le formulaire.
    / Reads the payment idempotency key sent by the form.

    LOCALISATION : laboutik/views.py

    La cle est creee par le serveur dans moyens_paiement() et posee dans
    #addition-form (champ cle_idempotence_paiement), ou directement dans
    #card-recharge-form (hx_card_recharge.html).
    / The key is created by moyens_paiement() or put in #card-recharge-form.

    :param donnees_post: QueryDict du POST
    :return: uuid.UUID, ou None si absente ou mal formee (ancien client)
    """
    valeur_recue = donnees_post.get("cle_idempotence_paiement", "")
    if not valeur_recue:
        return None
    try:
        return uuid_module.UUID(str(valeur_recue))
    except ValueError:
        return None


def _numero_de_verrou_du_paiement(cle_idempotence):
    """
    Texte qui identifie le verrou PostgreSQL de ce paiement.
    On ajoute le schema du lieu : deux lieux n'attendent jamais l'un l'autre.
    / Text naming the PostgreSQL lock of this payment, prefixed by the tenant schema.
    """
    return f"laboutik-paiement:{connection.schema_name}:{cle_idempotence}"


def _executer_avec_cle_idempotence(request, fonction_de_paiement):
    """
    Execute un paiement une seule fois par cle d'idempotence.
    / Runs a payment only once per idempotency key.

    LOCALISATION : laboutik/views.py

    Appelee par payer(), payer_complementaire(), PartageViewSet.payer_une_part() et
    PartageViewSet.offrir_le_reste().

    LE PROBLEME : un double appui sur « Valider » (ou un renvoi apres une
    coupure reseau) envoie deux fois le meme paiement. Sans protection,
    le client est debite deux fois.
    / A double tap (or a network retry) sends the same payment twice.

    LA SOLUTION :
    1. On pose un verrou PostgreSQL sur la cle (pg_advisory_lock).
       La 2e requete attend que la 1re ait fini.
    2. On regarde si une LigneArticle porte deja cette cle (uuid_transaction).
       Si oui : le paiement est deja fait, on ne rejoue rien.
    3. Sinon, on execute le paiement. La cle devient son uuid_transaction.
    4. On retire le verrou, meme en cas d'erreur (finally).
    / 1. PostgreSQL lock on the key. 2. A LigneArticle already carries it →
    already paid, replay nothing. 3. Otherwise pay, the key becomes the
    uuid_transaction. 4. Always release the lock.

    Pourquoi un verrou de SESSION et pas un bloc atomic() autour de tout :
    les fonctions de paiement ont deja leurs propres blocs atomic. Les
    englober changerait ce qui est annule en cas d'erreur. Le verrou de
    session ne touche pas aux transactions. ATOMIC_REQUESTS est desactive :
    la 1re requete a donc tout valide en base avant de rendre le verrou.
    / Session lock, not an outer atomic(): payment code already has its own
    atomic blocks. ATOMIC_REQUESTS is off, so the first request has committed
    before releasing the lock.

    Pourquoi pas cache.add() : si memcached tombe, tous les paiements seraient
    refuses (voir ignore_exc dans settings.py).
    / Not cache.add(): a memcached outage would block every payment.

    :param request: requete Django (POST)
    :param fonction_de_paiement: methode a appeler, avec la signature
        (request, uuid_transaction_impose=None)
    :return: la reponse HTML du paiement, ou un message « deja enregistre »
    """
    cle_idempotence = _lire_cle_idempotence_paiement(request.POST)

    # Pas de cle : ancien client, ou parcours qui ne passe pas par
    # moyens_paiement. On paie comme avant.
    # / No key: old client or path skipping moyens_paiement. Pay as before.
    if cle_idempotence is None:
        return fonction_de_paiement(request)

    numero_de_verrou = _numero_de_verrou_du_paiement(cle_idempotence)
    with connection.cursor() as curseur:
        curseur.execute("SELECT pg_advisory_lock(hashtext(%s))", [numero_de_verrou])
    try:
        # Deux traces possibles d'un paiement déjà fait : ses lignes (tous les chemins)
        # ou sa vente (chemins passés au service de vente : `Vente.idempotency_key`
        # reprend la clé). L'une OU l'autre suffit à ne rien rejouer.
        # / Two traces of a payment already made: its lines or its sale. Either one
        #   is enough to replay nothing.
        lignes_deja_enregistrees = LigneArticle.objects.filter(
            uuid_transaction=cle_idempotence
        ).exists()
        vente_deja_enregistree = Vente.objects.filter(
            idempotency_key=str(cle_idempotence)
        ).exists()
        # 3e trace : une part d'une addition partagee. Une part « montant » n'ecrit
        # aucune ligne, mais son reglement porte la cle comme uuid (PartageViewSet).
        # / 3rd trace: a shared-bill part's payment carries the key as its uuid.
        reglement_deja_enregistre = Reglement.objects.filter(
            uuid=cle_idempotence
        ).exists()
        paiement_deja_enregistre = (
            lignes_deja_enregistrees
            or vente_deja_enregistree
            or reglement_deja_enregistre
        )
        if paiement_deja_enregistre:
            logger.warning(
                f"Paiement en double ignore (cle {cle_idempotence}) : "
                f"les lignes existent deja"
            )
            contexte_deja_enregistre = {
                "action": "initUrlAddition();",
                "msg_type": "success",
                "msg_content": _(
                    "Ce paiement est déjà enregistré. Il n'a pas été encaissé une deuxième fois."
                ),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", contexte_deja_enregistre
            )

        return fonction_de_paiement(request, uuid_transaction_impose=cle_idempotence)
    finally:
        with connection.cursor() as curseur:
            curseur.execute(
                "SELECT pg_advisory_unlock(hashtext(%s))", [numero_de_verrou]
            )


def _lire_cle_idempotence_envoi(donnees_post):
    """
    Lit la cle d'idempotence d'un envoi du panier.
    / Reads the idempotency key of a cart send.

    LOCALISATION : laboutik/views.py

    La cle est posee dans #addition-form (champ cle_idempotence_envoi) au rendu de
    la caisse, puis remplacee apres chaque envoi reussi
    (partial/_cle_idempotence_envoi.html).
    / Set at render in #addition-form, replaced after each successful send.

    :param donnees_post: QueryDict du POST
    :return: uuid.UUID, ou None si absente ou mal formee (page ouverte avant le
        deploiement)
    """
    valeur_recue = donnees_post.get("cle_idempotence_envoi", "")
    if not valeur_recue:
        return None
    try:
        return uuid_module.UUID(str(valeur_recue))
    except ValueError:
        return None


def _ajouter_la_cle_d_envoi_suivante(request, reponse):
    """
    Ajoute a la reponse une nouvelle cle d'envoi, hors bande.
    / Appends a new send key to the response, out-of-band.

    LOCALISATION : laboutik/views.py

    Le panier suivant doit partir avec une autre cle : sinon son envoi serait pris
    pour un 2e appui sur le panier precedent, et il ne serait pas enregistre.
    / The next cart needs another key, or its send would be taken for a repeat.

    :param request: requete Django
    :param reponse: HttpResponse de l'envoi
    :return: la meme reponse, avec le champ hors bande a la fin
    """
    reponse_de_la_nouvelle_cle = render(
        request,
        "laboutik/partial/_cle_idempotence_envoi.html",
        {"cle_idempotence_envoi": uuid_module.uuid4()},
    )
    reponse.content = (
        reponse.content.decode() + reponse_de_la_nouvelle_cle.content.decode()
    ).encode()
    return reponse


def _executer_un_envoi_une_seule_fois(
    request, fonction_d_envoi, fonction_de_reponse_deja_envoye
):
    """
    Execute un envoi du panier une seule fois par cle d'idempotence.
    / Runs a cart send only once per idempotency key.

    LOCALISATION : laboutik/views.py

    Appelee par CommandeViewSet (ajouter_a_la_table, envoyer_en_preparation) et
    VentesEnPauseViewSet.mettre_en_pause.

    LE PROBLEME : en salle, le wifi est souvent faible. Si la reponse d'un envoi se
    perd, le panier reste plein et le caissier appuie de nouveau. Sans protection,
    les lignes sont ecrites deux fois : la table paie deux fois, et le stock est
    reserve deux fois.
    / Weak wifi: a lost response makes the cashier tap again, writing lines twice.

    LA SOLUTION (meme principe que _executer_avec_cle_idempotence pour le paiement) :
    1. Un verrou PostgreSQL sur la cle : un 2e envoi attend la fin du 1er.
    2. Les lignes d'un envoi portent la cle comme uuid_transaction. Si une ligne
       porte deja cette cle, l'envoi est deja fait : on ne reecrit rien.
    3. Sinon, on execute l'envoi avec cette cle.
    4. Un envoi reussi (statut 200) renvoie une nouvelle cle, hors bande, pour le
       panier suivant.
    5. On retire le verrou, meme en cas d'erreur (finally).
    / 1. Lock on the key. 2. A line already carries it: replay nothing. 3. Otherwise
    send with this key. 4. A successful send returns a new key. 5. Always unlock.

    Sans cle (page ouverte avant le deploiement) : l'envoi se fait sans protection.
    / No key (page opened before the deployment): sent without protection.

    :param request: requete Django (POST de #addition-form)
    :param fonction_d_envoi: fonction (request, cle_de_l_envoi) -> HttpResponse
    :param fonction_de_reponse_deja_envoye: fonction (request) -> HttpResponse, la
        reponse quand l'envoi est deja enregistre
    :return: HttpResponse
    """
    cle_de_l_envoi = _lire_cle_idempotence_envoi(request.POST)
    if cle_de_l_envoi is None:
        return fonction_d_envoi(request, None)

    numero_de_verrou = f"laboutik-envoi:{connection.schema_name}:{cle_de_l_envoi}"
    with connection.cursor() as curseur:
        curseur.execute("SELECT pg_advisory_lock(hashtext(%s))", [numero_de_verrou])
    try:
        envoi_deja_enregistre = LigneArticle.objects.filter(
            uuid_transaction=cle_de_l_envoi
        ).exists()
        if envoi_deja_enregistre:
            logger.warning(
                f"Envoi du panier en double ignore (cle {cle_de_l_envoi}) : "
                f"les lignes existent deja"
            )
            reponse = fonction_de_reponse_deja_envoye(request)
        else:
            reponse = fonction_d_envoi(request, cle_de_l_envoi)
    finally:
        with connection.cursor() as curseur:
            curseur.execute(
                "SELECT pg_advisory_unlock(hashtext(%s))", [numero_de_verrou]
            )

    if reponse.status_code == 200:
        _ajouter_la_cle_d_envoi_suivante(request, reponse)
    return reponse


def _diviseur_de_la_quantite_saisie(produit):
    """
    Le nombre qui convertit la quantité saisie au poids ou au volume dans l'unité du
    prix : 1000 (grammes → kilo) ou 100 (centilitres → litre).
    / Converts the typed weight/volume into the price unit: 1000 (g → kg) or 100 (cl → L).

    LOCALISATION : laboutik/views.py

    Une seule règle pour le prix (`_montant_poids_mesure_en_centimes`) et pour le coût
    d'achat (`_creer_lignes_articles`) : les deux doivent diviser de la même façon.
    / One rule for the price and the purchase cost: both must divide the same way.

    :param produit: Product vendu au poids/mesure
    :return: Decimal (1000 ou 100)
    """
    # getattr avec defaut marche sur une relation OneToOne inverse absente
    # (RelatedObjectDoesNotExist herite d'AttributeError).
    # Sans stock, on suppose des grammes, comme la tuile.
    # / getattr default works on a missing reverse OneToOne. No stock → grams.
    stock_du_produit = getattr(produit, "stock_inventaire", None)
    unite_en_centilitres = stock_du_produit is not None and stock_du_produit.unite == "CL"
    if unite_en_centilitres:
        return Decimal(100)
    return Decimal(1000)


def _montant_poids_mesure_en_centimes(produit, prix_obj, quantite_saisie):
    """
    Calcule le prix d'une vente au poids ou au volume, en centimes.
    / Computes the price of a weight/volume sale, in cents.

    LOCALISATION : laboutik/views.py

    Le tarif porte un prix de reference : prix au kg (stock en grammes)
    ou prix au litre (stock en centilitres). Le caissier saisit une quantite
    en g ou en cl. On divise donc par 1000 (g → kg) ou par 100 (cl → L).
    C'est la meme regle que la tuile (_construire_donnees_articles, unite_saisie_label)
    et que l'affichage dans tarif.js (data-diviseur).
    / The price is per kg (stock in grams) or per litre (stock in cl).
    Same rule as the tile and tarif.js: divide by 1000 (g) or 100 (cl).

    Exemple : 350 g de comte a 20 €/kg → 0,350 kg x 2000 = 700 centimes.

    Le montant est calcule par la seule formule d'argent du projet
    (`calculer_montants_article`), sur la quantite et le prix que la ligne de vente
    portera (`_quantite_reelle_d_une_pesee`, `_prix_de_reference_en_centimes`) : ce que
    la caisse fait encaisser vaut donc exactement le total catalogue de la ligne.
    / Computed by the only money formula, on the line's own quantity and price: what
    the register collects equals the line's catalogue total.

    :param produit: Product vendu au poids/mesure
    :param prix_obj: Price avec poids_mesure=True (prix de reference en euros)
    :param quantite_saisie: int, quantite en g ou en cl (> 0)
    :return: int, montant en centimes (arrondi demi-haut)
    """
    montants_de_la_pesee = calculer_montants_article(
        prix_unitaire=_prix_de_reference_en_centimes(prix_obj),
        quantite=_quantite_reelle_d_une_pesee(produit, quantite_saisie),
        taux_tva=Decimal("0"),
    )
    return montants_de_la_pesee["total_catalogue"]


def _quantite_reelle_d_une_pesee(produit, quantite_saisie):
    """
    La quantite reelle d'une pesee, dans l'unite du prix : des kg (stock en grammes,
    ou sans stock) ou des litres (stock en centilitres) (D15).
    / The real quantity of a weighing, in the price unit: kg or litres (D15).

    LOCALISATION : laboutik/views.py

    La quantite est arrondie D'ABORD : kg a 3 decimales, litres a 2 decimales. Le
    montant est calcule ensuite, une seule fois, sur cette quantite arrondie. La saisie
    est un nombre entier de grammes ou de centilitres : l'arrondi est exact.
    Exemple : 350 g → Decimal("0.350") ; 33 cl → Decimal("0.33").
    / Rounded FIRST (kg: 3 decimals, litres: 2), then the amount is computed once.

    :param produit: Product vendu au poids/mesure
    :param quantite_saisie: int, quantite en g ou en cl (> 0)
    :return: Decimal
    """
    diviseur = _diviseur_de_la_quantite_saisie(produit)
    if diviseur == Decimal(100):
        pas_d_arrondi = Decimal("0.01")
    else:
        pas_d_arrondi = Decimal("0.001")
    quantite_exacte = Decimal(quantite_saisie) / diviseur
    return quantite_exacte.quantize(pas_d_arrondi, rounding=ROUND_HALF_UP)


def _prix_de_reference_en_centimes(prix_obj):
    """
    Le prix de reference d'un tarif au poids ou au volume (prix au kg ou au litre), en
    centimes entiers.
    / The reference price of a weight/volume price (per kg or litre), in whole cents.

    LOCALISATION : laboutik/views.py

    :param prix_obj: Price avec poids_mesure=True (prix en euros)
    :return: int
    """
    prix_exact_en_centimes = Decimal(prix_obj.prix) * 100
    prix_arrondi = prix_exact_en_centimes.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    # Ce `int()` ne tronque rien : le Decimal est deja arrondi au centime entier.
    # / This int() truncates nothing: already rounded to a whole cent.
    return int(prix_arrondi)


def _quantite_et_prix_unitaire_de_la_ligne(article):
    """
    La quantite et le prix unitaire (centimes) de la ligne de vente d'un article du
    panier : UNE ligne par article, quelle que soit la facon de payer.
    / The quantity and unit price of a cart item's sale line: ONE line per item.

    LOCALISATION : laboutik/views.py

    Trois cas :
    - vente au poids ou au volume (D15) : la quantite reelle en kg ou en litres
      (`_quantite_reelle_d_une_pesee`), au prix du kg ou du litre. Une pesee est un
      article : sa quantite de panier vaut 1 (`_extraire_articles_du_panier` refuse le
      reste) ;
    - retour de consigne (D13) : quantite NEGATIVE, prix POSITIF (le prix du gobelet
      rendu). Le panier porte le prix negatif du retour (`prix_centimes`) : la ligne
      en prend l'oppose ;
    - sinon : la quantite du panier, au prix du panier.
    / Weight/volume: real kg or litres at the price per kg/litre. Deposit return:
    negative quantity, positive price. Otherwise: cart quantity and price.

    APPELEE PAR : `_creer_lignes_articles` et `_creer_lignes_articles_cascade`.

    :param article: dict de `_extraire_articles_du_panier()`
    :return: tuple (quantite : int ou Decimal, prix unitaire : int)
    """
    produit = article["product"]
    prix_obj = article["price"]
    weight_amount = article.get("weight_amount")

    vente_au_poids = bool(weight_amount) and prix_obj.poids_mesure
    if vente_au_poids:
        quantite_de_la_ligne = _quantite_reelle_d_une_pesee(produit, weight_amount)
        prix_unitaire_de_la_ligne = _prix_de_reference_en_centimes(prix_obj)
        return (quantite_de_la_ligne, prix_unitaire_de_la_ligne)

    if produit.methode_caisse == Product.RETOUR_CONSIGNE:
        quantite_de_la_ligne = -int(article["quantite"])
        prix_unitaire_de_la_ligne = -int(article["prix_centimes"])
        return (quantite_de_la_ligne, prix_unitaire_de_la_ligne)

    return (int(article["quantite"]), int(article["prix_centimes"]))


def _extraire_articles_du_panier(donnees_post, point_de_vente, recharge_permise=False):
    """
    Extrait les articles du formulaire POST et les charge depuis la DB.
    Extracts articles from the POST form and loads them from DB.

    LOCALISATION : laboutik/views.py

    Le formulaire d'addition envoie les quantités avec les clés :
    - "repid-<product_uuid>" (articles mono-tarif, ancien format)
    - "repid-<product_uuid>--<price_uuid>" (articles multi-tarif)
    - "custom-<product_uuid>--<price_uuid>" (montant prix libre en centimes)
    The addition form sends quantities with keys:
    - "repid-<product_uuid>" (single-rate articles, old format)
    - "repid-<product_uuid>--<price_uuid>" (multi-rate articles)
    - "custom-<product_uuid>--<price_uuid>" (free price amount in cents)

    :param donnees_post: QueryDict ou dict des données POST
    :param point_de_vente: instance PointDeVente (pour filtrer les produits autorisés)
    :param recharge_permise: True si le responsable de la caisse est en « mode
        recharge » (`_le_responsable_peut_recharger(request)`). Sinon, un panier
        avec une recharge est refusé (ValueError).
    :return: liste de dicts {'product', 'price', 'quantite', 'prix_centimes', 'custom_amount_centimes', 'weight_amount'}
    """
    articles_extraits = PanierSerializer.extraire_articles_du_post(donnees_post)
    if not articles_extraits:
        return []

    # Charge en une seule requete les produits DU PANIER qui sont dans ce PV, avec
    # leurs tarifs precharges. Jamais tout le PV : un panier contient 1 a 3 articles,
    # un PV peut en avoir des dizaines, et cette fonction tourne deux fois par vente
    # (moyens_paiement, puis payer).
    # Memes tarifs que les tuiles (voir _tarifs_vendables_a_la_caisse) : un POST
    # force avec un autre tarif est donc refuse aussi.
    # / Load, in one query, the CART's products that belong to this POS, with their
    # prices. Never the whole POS. Same prices as the tiles.
    prix_euros_prefetch = Prefetch(
        "prices",
        queryset=_tarifs_vendables_a_la_caisse(),
        to_attr="prix_euros",
    )

    # Les identifiants du panier qui sont des UUID de produit.
    # Les autres sont ecartes ICI seulement, et traites plus bas comme avant :
    # - un billet a un identifiant compose « {event_uuid}__{price_uuid} », charge a part ;
    # - un identifiant faux ferait planter le filtre `uuid__in` (ValidationError, 500) :
    #   l'article finit refuse plus bas (« non trouve dans le PV »).
    # / Cart ids that are product UUIDs. Others are skipped here only: tickets are
    # loaded below, a bad id would crash `uuid__in` and is refused below.
    uuids_des_produits_du_panier = []
    for article_data in articles_extraits:
        identifiant_de_l_article = article_data["uuid"]
        try:
            uuid_module.UUID(identifiant_de_l_article)
        except ValueError:
            continue
        uuids_des_produits_du_panier.append(identifiant_de_l_article)

    # Produits du PV : ceux avec methode_caisse (articles POS) OU categorie_article=ADHESION
    # Les adhesions n'ont pas forcement de methode_caisse (elles sont identifiees par categorie_article).
    # Le filtre sur le PV reste : un produit d'un autre PV glisse dans le panier est refuse.
    # / POS products: those with methode_caisse (POS articles) OR categorie_article=ADHESION
    # Memberships don't necessarily have methode_caisse (identified by categorie_article).
    # The POS filter stays: a product from another POS is refused.
    produits_du_panier_presents_dans_le_pv = {
        str(p.uuid): p
        for p in point_de_vente.products.filter(
            Q(methode_caisse__isnull=False) | Q(categorie_article=Product.ADHESION),
            uuid__in=uuids_des_produits_du_panier,
        )
        .select_related("stock_inventaire")
        .prefetch_related(prix_euros_prefetch)
    }

    articles_panier = []
    for article_data in articles_extraits:
        uuid_str = article_data["uuid"]
        quantite = article_data["quantite"]
        price_uuid_str = article_data.get("price_uuid")
        custom_amount_centimes = article_data.get("custom_amount_centimes")
        weight_amount = article_data.get("weight_amount")

        # --- Articles BILLETTERIE : ID composite "{event_uuid}__{price_uuid}" ---
        # Le JS envoie repid-{event_uuid}__{price_uuid} pour les tuiles billet.
        # On sépare event UUID et price UUID, puis on charge le Product via la Price.
        # / BILLETTERIE articles: composite ID "{event_uuid}__{price_uuid}".
        # The JS sends repid-{event_uuid}__{price_uuid} for ticket tiles.
        # We split event UUID and price UUID, then load the Product via the Price.
        produit = None
        event_billet = None
        est_billet = False

        if "__" in uuid_str and point_de_vente.comportement == PointDeVente.BILLETTERIE:
            event_uuid_str, price_uuid_str_billet = uuid_str.split("__", 1)
            try:
                prix_billet = Price.objects.select_related("product").get(
                    uuid=price_uuid_str_billet,
                    publish=True,
                    asset__isnull=True,
                )
            except Price.DoesNotExist:
                logger.warning(
                    f"Price {price_uuid_str_billet} introuvable "
                    f"(billet PV {point_de_vente.name})"
                )
                continue
            produit = prix_billet.product
            price_uuid_str = str(prix_billet.uuid)
            est_billet = True
            # Retrouver l'event depuis l'UUID composite
            # / Find the event from the composite UUID
            event_billet = Event.objects.filter(uuid=event_uuid_str).first()
            # Prefetch les prix EUR du produit (necessaire pour la validation)
            # / Prefetch product's EUR prices (needed for validation)
            produit.prix_euros = list(
                produit.prices.filter(publish=True, asset__isnull=True).order_by(
                    "order"
                )
            )

        # --- Articles POS classiques : chercher par Product UUID ---
        # / Standard POS articles: look up by Product UUID
        if produit is None:
            produit = produits_du_panier_presents_dans_le_pv.get(uuid_str)

        # --- Recharges : acceptees depuis TOUS les points de vente ---
        # Un produit de recharge du lieu est accepte meme s'il n'est pas dans
        # le M2M du PV (voir _produits_de_recharge_du_lieu). La vente reste
        # enregistree sur CE point de vente.
        # / Top-ups: accepted from EVERY POS, even outside the POS M2M.
        if produit is None:
            uuid_est_valide = True
            try:
                uuid_module.UUID(uuid_str)
            except ValueError:
                uuid_est_valide = False
            if uuid_est_valide:
                produit = _produits_de_recharge_du_lieu().filter(uuid=uuid_str).first()

        if produit is None:
            logger.warning(
                f"Produit {uuid_str} non trouvé dans le PV {point_de_vente.name}"
            )
            continue

        # Recharge temps desactivee : refuser un produit TM, meme dans un POST force.
        # Sinon il serait encaisse en euros sans crediter de temps.
        # / Time top-up disabled: reject a TM product, even in a forged POST.
        if produit.methode_caisse == Product.RECHARGE_TEMPS:
            logger.warning(
                f"Produit {produit.name} (recharge temps) refusé : fonction désactivée"
            )
            continue

        # Une recharge n'est acceptee que si le responsable de la caisse est en
        # « mode recharge », LU EN BASE par l'appelant (session). Sans ce controle,
        # un POST force rechargerait une carte sans le droit : l'ecran cache la
        # recharge, il ne l'interdit pas.
        # / A top-up is accepted only when the register's manager is in top-up
        #   mode, read from the database by the caller (session).
        if produit.methode_caisse in METHODES_RECHARGE:
            if not recharge_permise:
                raise ValueError(_("Ce responsable de caisse n'a pas le droit de recharger."))

        _retirer_les_tarifs_en_points_non_vendables(produit)

        if not produit.prix_euros:
            logger.warning(f"Produit {produit.name} n'a pas de tarif publié")
            continue

        # Si un price_uuid est fourni (multi-tarif), charger ce Prix spécifique
        # If a price_uuid is provided (multi-rate), load that specific Price
        if price_uuid_str:
            prix_obj = None
            for p in produit.prix_euros:
                if str(p.uuid) == price_uuid_str:
                    prix_obj = p
                    break
            if prix_obj is None:
                logger.warning(f"Prix {price_uuid_str} non trouvé pour {produit.name}")
                continue
        else:
            # Ancien format : premier prix EUR
            # Old format: first EUR price
            prix_obj = produit.prix_euros[0]

        # Valider le prix libre ou poids/mesure (custom_amount_centimes)
        # Pour le poids/mesure : le serveur recalcule le montant (quantite x prix de reference).
        # Pour le prix libre : le montant doit etre >= au minimum (prix de base).
        # Pour les autres tarifs : un montant custom est rejete.
        # / Validate free price or weight/volume (custom_amount_centimes)
        # Weight/volume: server recomputes the amount. Free price: amount >= minimum.
        # Other prices: a custom amount is rejected.

        # Un poids n'a de sens que pour un tarif au poids. L'ecran n'envoie jamais de
        # champ `weight-` pour un tarif a la piece : un tel envoi est forge. Accepte, il
        # poserait `weight_quantity` sur la ligne, qui passerait pour une pesee (« kg »
        # au ticket et a l'admin, avoir partiel refuse). Refus, avant toute ecriture.
        # / A weight only makes sense for a weight price. Sent for a per-item price, it
        # is a forged post: refused before writing anything.
        poids_envoye_pour_un_tarif_a_la_piece = (
            weight_amount is not None and not prix_obj.poids_mesure
        )
        if poids_envoye_pour_un_tarif_a_la_piece:
            raise ValueError(
                _(
                    "Un poids ne se vend que sur un tarif au poids : poids refusé "
                    "pour « %(nom)s »."
                )
                % {"nom": produit.name}
            )

        if prix_obj.poids_mesure:
            # Poids/mesure : le serveur recalcule le montant lui-meme.
            # On ne fait jamais confiance au montant envoye par le JS :
            # un client modifie pourrait vendre 1 kg a 1 centime.
            # On part de la quantite saisie (weight_amount, en g ou en cl)
            # et du prix de reference du tarif (prix au kg ou au litre).
            # / Weight/volume: the server recomputes the amount itself and never
            # trusts the JS amount. Based on the entered quantity and the price per kg/L.
            quantite_saisie_est_valide = (
                weight_amount is not None and weight_amount > 0
            )
            if not quantite_saisie_est_valide:
                logger.warning(
                    f"Quantite poids/mesure absente ou invalide ({weight_amount}) "
                    f"pour {prix_obj.name} : article ignore"
                )
                continue

            # Une pesee est UN article : sa ligne porte la quantite reelle (kg, L).
            # L'ecran envoie chaque pesee sur sa propre ligne de panier (suffixe --N,
            # tests/PIEGES.md 66), toujours en quantite 1. Une autre quantite vient d'un
            # envoi forge : refus, avant toute ecriture.
            # / A weighing is ONE item, always sent with quantity 1. Anything else is a
            # forged post: refused before writing anything.
            if quantite != 1:
                raise ValueError(
                    _(
                        "Une pesée se vend une seule fois par ligne : quantité "
                        "%(quantite)s refusée pour « %(nom)s »."
                    )
                    % {"quantite": quantite, "nom": produit.name}
                )

            montant_recalcule_centimes = _montant_poids_mesure_en_centimes(
                produit, prix_obj, weight_amount
            )

            # Un ecart avec le montant du JS n'est pas normal : on le trace.
            # / A gap with the JS amount is not normal: log it.
            montant_du_js_est_different = (
                custom_amount_centimes is not None
                and abs(custom_amount_centimes - montant_recalcule_centimes) > 1
            )
            if montant_du_js_est_different:
                logger.warning(
                    f"Montant poids/mesure du client ({custom_amount_centimes}) "
                    f"different du montant serveur ({montant_recalcule_centimes}) "
                    f"pour {prix_obj.name} : montant serveur retenu"
                )

            custom_amount_centimes = montant_recalcule_centimes

        elif custom_amount_centimes is not None:
            if prix_obj.free_price:
                # Prix libre : le montant doit etre >= au minimum
                # / Free price: amount must be >= minimum
                prix_minimum_centimes = int(round(prix_obj.prix * 100))
                if custom_amount_centimes < prix_minimum_centimes:
                    raise ValueError(
                        _(
                            "Montant libre (%(montant)s) inférieur au minimum (%(minimum)s)"
                        )
                        % {
                            "montant": euros_a_la_francaise(custom_amount_centimes),
                            "minimum": euros_a_la_francaise(prix_minimum_centimes),
                        }
                    )
            else:
                # Ni prix libre ni poids/mesure : rejeter le custom_amount
                # / Neither free price nor weight/volume: reject custom_amount
                logger.warning(f"Prix {prix_obj.name} n'accepte pas de montant custom")
                custom_amount_centimes = None

        # Le prix effectif : montant custom (prix libre) ou prix standard
        # Effective price: custom amount (free price) or standard price
        prix_en_centimes = custom_amount_centimes or int(round(prix_obj.prix * 100))

        # Un retour de consigne rend le prix du gobelet qu'il rembourse, jamais le sien
        # (D11). Sans consigne reliée, `_prix_de_la_consigne_remboursee_en_centimes`
        # lève une ValueError au message clair : l'appelant refuse la vente (400)
        # avant toute écriture.
        # / A deposit return gives back the cup's price. Without a link: ValueError,
        #   the caller refuses the sale before writing anything.
        if produit.methode_caisse == Product.RETOUR_CONSIGNE:
            prix_en_centimes = _prix_de_la_consigne_remboursee_en_centimes(produit)

        # Pass : un article par événement, au prix de sa ligne. La vente a donc une ligne
        # et une réservation par événement.
        # / Pass: one article per event, at its line price.
        if est_billet and produit.est_un_pass:
            articles_panier.extend(
                _deplier_l_article_pass(
                    produit, prix_obj, quantite, event_billet, custom_amount_centimes
                )
            )
            continue

        articles_panier.append(
            {
                "product": produit,
                "price": prix_obj,
                "quantite": quantite,
                "prix_centimes": prix_en_centimes,
                "custom_amount_centimes": custom_amount_centimes,
                "weight_amount": weight_amount,
                "est_billet": est_billet,
                "event": event_billet,
            }
        )

    return articles_panier


def _deplier_l_article_pass(
    produit_pass, tarif_pass, quantite, evenement_de_la_tuile, montant_saisi_en_centimes=None
):
    """
    Transforme l'article « pass » de la caisse en un article billet par événement, avec
    les mêmes identifiants de pass. Refuse (ValueError) si l'événement de la tuile n'est
    pas dans le pass, si le pass n'est plus vendable au comptoir, ou si le stock est épuisé.
    Au comptoir, le pass se vend encore le premier jour, après le début de l'événement.
    Pass à prix libre : `montant_saisi_en_centimes` (pour un pass, minimum déjà vérifié)
    est réparti entre les événements (services_pass.repartir_le_montant_du_pass).
    / Turns the register "pass" article into one ticket article per event.

    LOCALISATION : laboutik/views.py
    """
    from BaseBillet.services_pass import deplier_le_pass, repartir_le_montant_du_pass

    pass_deplie = deplier_le_pass(produit_pass, quantite)
    evenements_du_pass = []
    for ligne_du_pass in pass_deplie["lignes_du_pass"]:
        evenements_du_pass.append(ligne_du_pass.evenement)

    if evenement_de_la_tuile not in evenements_du_pass:
        raise ValueError(_("Cet événement ne fait pas partie du pass."))
    if not produit_pass.pass_est_vendable(quantite_demandee=quantite, vente_au_comptoir=True):
        raise ValueError(
            _("Le pass « %(pass)s » n'est plus disponible.") % {"pass": produit_pass.name}
        )

    # Vérifié ici pour un message clair au caissier : l'erreur levée plus tard, sous
    # verrou, par _creer_billets_depuis_panier n'est pas rattrapée par la vue.
    # / Checked here for a clear message: the later check under lock is not caught.
    if tarif_pass.out_of_stock(quantite_demandee=quantite):
        raise ValueError(
            _("Plus de pass « %(pass)s » disponible.") % {"pass": produit_pass.name}
        )

    parts_en_centimes = []
    for ligne_du_pass in pass_deplie["lignes_du_pass"]:
        parts_en_centimes.append(int(round(ligne_du_pass.prix * 100)))
    if tarif_pass.free_price and montant_saisi_en_centimes is not None:
        parts_en_centimes = repartir_le_montant_du_pass(
            pass_deplie["lignes_du_pass"], montant_saisi_en_centimes
        )

    articles_du_pass = []
    for numero_de_la_ligne, ligne_du_pass in enumerate(pass_deplie["lignes_du_pass"]):
        part_en_centimes = parts_en_centimes[numero_de_la_ligne]
        articles_du_pass.append(
            {
                "product": produit_pass,
                "price": tarif_pass,
                "quantite": quantite,
                "prix_centimes": part_en_centimes,
                "custom_amount_centimes": None,
                "weight_amount": None,
                "est_billet": True,
                "event": ligne_du_pass.evenement,
                "prix_dans_le_pass": Decimal(part_en_centimes) / 100,
                "identifiants_des_passes": pass_deplie["identifiants_des_passes"],
            }
        )
    return articles_du_pass


def _calculer_total_panier_centimes(articles_panier):
    """
    Calcule le total du panier en centimes.
    Calculates the cart total in centimes.

    :param articles_panier: liste de dicts retournée par _extraire_articles_du_panier()
    :return: total en centimes (int)
    """
    total_centimes = 0
    for article in articles_panier:
        total_centimes += article["prix_centimes"] * article["quantite"]
    return total_centimes


def _construire_recapitulatif_articles(articles_panier, prenom_client, nom_client):
    """
    Construit la liste d'articles pour l'ecran recapitulatif client.
    Chaque article a un texte adaptatif selon son type (recharge, adhesion, billet, vente).
    / Builds the article list for the client recap screen.
    Each article gets adaptive text based on its type (top-up, membership, ticket, sale).

    LOCALISATION : laboutik/views.py

    Utilise par identifier_client() pour les deux cas :
    - User identifie (carte avec user OU formulaire email)
    - Carte anonyme avec recharge seule (prenom_client = tag_id)
    / Used by identifier_client() for both cases:
    - Identified user (card with user OR email form)
    - Anonymous card with top-up only (prenom_client = tag_id)

    :param articles_panier: liste de dicts retournee par _extraire_articles_du_panier()
    :param prenom_client: prenom du client ou tag_id de la carte (str)
    :param nom_client: nom du client ou chaine vide (str)
    :return: liste de dicts {'description': str, 'prix_total_euros': float}
    """
    # Utilise la constante module METHODES_RECHARGE (ligne ~721)
    # / Uses the module-level METHODES_RECHARGE constant
    articles_pour_recapitulatif = []

    for article in articles_panier:
        produit = article["product"]
        prix_unitaire_euros = article["prix_centimes"] / 100
        quantite = article["quantite"]
        prix_total_euros = prix_unitaire_euros * quantite

        if (
            hasattr(produit, "methode_caisse")
            and produit.methode_caisse in METHODES_RECHARGE
        ):
            description = _("Recharge %(montant)s → carte de %(prenom)s") % {
                "montant": euros_a_la_francaise(article["prix_centimes"]),
                "prenom": prenom_client,
            }
        elif produit.categorie_article == Product.ADHESION:
            description = _("%(nom_prix)s → rattachée à %(prenom)s %(nom)s") % {
                "nom_prix": article["price"].name,
                "prenom": prenom_client,
                "nom": nom_client.upper() if nom_client else "",
            }
        elif article.get("est_billet", False):
            event_name = article["event"].name if article.get("event") else "?"
            description = _("Billet %(nom)s — %(event)s") % {
                "nom": article["price"].name,
                "event": event_name,
            }
        else:
            description = f"{produit.name} × {quantite}"

        articles_pour_recapitulatif.append(
            {
                "description": description,
                "prix_total_euros": prix_total_euros,
            }
        )

    return articles_pour_recapitulatif


def _produits_de_recharge_payante_du_lieu():
    """
    Les recharges payantes (RE) du lieu, chacune avec ses tarifs fixes.
    / The venue's paid top-ups (RE), each with its fixed prices.

    LOCALISATION : laboutik/views.py

    Sert a la zone « Ajouter une recharge » de l'ecran « client identifie ».
    Seules les recharges PAYANTES y sont proposees : une recharge offerte
    (cadeau, temps) ne peut pas etre dans un panier payant
    (_panier_melange_recharge_cadeau_et_autres_articles).
    Le tarif libre n'est pas propose : seulement « +1 », « +5 », « +10 »...
    / Only PAID top-ups: a gift top-up cannot be in a paid cart. No free price.

    :return: liste de tuples (Product, [Price fixes])
    """
    produits_avec_leurs_tarifs_fixes = []
    for produit in _produits_de_recharge_du_lieu():
        if produit.methode_caisse != Product.RECHARGE_EUROS:
            continue
        tarifs_fixes = []
        for tarif in produit.prix_euros:
            if not tarif.free_price:
                tarifs_fixes.append(tarif)
        if tarifs_fixes:
            produits_avec_leurs_tarifs_fixes.append((produit, tarifs_fixes))
    return produits_avec_leurs_tarifs_fixes


def _la_zone_de_recharge_du_client_est_permise(
    request, point_de_vente, articles_panier, tag_id, panier_a_recharges
):
    """
    La zone « Ajouter une recharge » s'affiche-t-elle a l'ecran « client identifie » ?
    / Is the "Add a top-up" zone shown on the identified-client screen?

    LOCALISATION : laboutik/views.py

    Toutes les conditions, testees sur le panier RECU (avant l'ajout d'une ligne) :
    - un point de vente connu ;
    - une carte posee (tag_id) : la recharge credite une carte. Un client
      identifie par email seul ne la voit pas ;
    - le panier de la grille ne contient pas deja de recharge (drapeau
      panier_a_recharges) : ainsi, toutes les recharges du panier viennent de
      la zone, et « Retirer la recharge » ne touche qu'a elles ;
    - le responsable est en « mode recharge » (lu en base via la session) ;
    - le panier est en euros : pas de recharge dans un panier en points.
    / All conditions, tested on the RECEIVED cart: known POS, scanned card, no
      top-up from the grid, manager in top-up mode, euro cart.

    Spec : TECH_DOC/SESSIONS/RECHARGE_CAISSE/CHANTIER-02-recharge-au-panier-client-identifie.md

    :return: bool
    """
    if point_de_vente is None:
        return False
    if not tag_id:
        return False
    if panier_a_recharges:
        return False
    if not _le_responsable_peut_recharger(request):
        return False
    try:
        monnaie_du_panier = _monnaie_du_panier(articles_panier)
    except ValueError:
        return False
    if monnaie_du_panier is not None:
        return False
    return True


def _appliquer_l_appui_de_la_zone_de_recharge(
    donnees_du_panier,
    recharge_choisie,
    retirer_les_recharges,
    produits_de_recharge_payante,
):
    """
    Modifie la COPIE du POST selon l'appui fait dans la zone « Ajouter une recharge ».
    / Updates the POST COPY with the tap made in the "Add a top-up" zone.

    LOCALISATION : laboutik/views.py

    L'appui est deja valide par AppuiZoneRechargeClientSerializer
    (laboutik/serializers.py) : recharge_choisie est un couple (Product, Price)
    permis, jamais une valeur venue telle quelle du POST.
    - « +5 » (recharge_choisie) : ajoute 1 au champ repid-<produit>--<tarif>.
    - « Retirer la recharge » : supprime les lignes de toutes les recharges
      payantes du lieu (repid- et custom-).
    Les champs repid- des recharges vivent dans #addition-form, dans le conteneur
    #addition-recharges-du-client (cotton/addition.html), rempli par le serveur.
    / "+5" adds 1 to repid-<product>--<price>; "Remove" deletes every paid top-up
      line. The tap is already validated by the serializer.

    :param donnees_du_panier: copie modifiable du POST (QueryDict.copy())
    :param recharge_choisie: tuple (Product, Price) valide, ou None
    :param retirer_les_recharges: bool
    :param produits_de_recharge_payante: liste de _produits_de_recharge_payante_du_lieu()
    """
    if retirer_les_recharges:
        uuids_des_recharges = []
        for produit, _tarifs_fixes in produits_de_recharge_payante:
            uuids_des_recharges.append(str(produit.uuid))
        for nom_du_champ in list(donnees_du_panier.keys()):
            for prefixe in ("repid-", "custom-"):
                if not nom_du_champ.startswith(prefixe):
                    continue
                uuid_du_produit = nom_du_champ[len(prefixe):].split("--")[0]
                if uuid_du_produit in uuids_des_recharges:
                    del donnees_du_panier[nom_du_champ]
        return

    if recharge_choisie is None:
        return

    produit, tarif = recharge_choisie
    nom_du_champ = f"repid-{produit.uuid}--{tarif.uuid}"
    quantite_deja_au_panier = int(donnees_du_panier.get(nom_du_champ) or 0)
    donnees_du_panier[nom_du_champ] = str(quantite_deja_au_panier + 1)


def _contexte_de_la_zone_de_recharge_du_client(articles_panier, reaffichage_apres_un_appui):
    """
    Les donnees de la zone « Ajouter une recharge » pour le gabarit.
    / Data of the "Add a top-up" zone for the template.

    LOCALISATION : laboutik/views.py

    - produits : une ligne par recharge payante du lieu, avec ses tarifs fixes
      (boutons « +1 », « +5 »...). Le nom est affiche s'il y en a plusieurs.
    - champs_des_recharges : les champs caches repid- des recharges deja au
      panier, que le serveur renvoie hors bande dans #addition-recharges-du-client.
    - reaffichage_apres_un_appui : la popup est deja a l'ecran. Le gabarit coupe
      alors son animation d'entree, sinon elle clignote a chaque appui.
    / One row per paid top-up with its fixed prices, the hidden repid- fields of
      the top-ups already in the cart (sent out of band), and whether the popup is
      re-rendered after a tap (no entrance animation then).

    :return: dict
    """
    produits = []
    for produit, tarifs_fixes in _produits_de_recharge_payante_du_lieu():
        tarifs = []
        for tarif in tarifs_fixes:
            tarifs.append({"uuid": str(tarif.uuid), "prix_euros": tarif.prix})
        produits.append(
            {"uuid": str(produit.uuid), "nom": produit.asset.name, "tarifs": tarifs}
        )

    champs_des_recharges = []
    for article in articles_panier:
        if article["product"].methode_caisse != Product.RECHARGE_EUROS:
            continue
        champs_des_recharges.append(
            {
                "nom": f"repid-{article['product'].uuid}--{article['price'].uuid}",
                "quantite": article["quantite"],
            }
        )

    return {
        "produits": produits,
        "champs_des_recharges": champs_des_recharges,
        "reaffichage_apres_un_appui": reaffichage_apres_un_appui,
    }


def _rendre_popup_paiement_client_identifie(
    request,
    point_de_vente,
    articles_panier,
    total_centimes,
    moyens_paiement_du_post,
    client_email,
    client_prenom,
    client_nom,
    client_solde,
    tag_id,
    panier_a_recharges,
    panier_a_adhesions,
    panier_a_billets,
    zone_de_recharge_du_client=None,
):
    """
    Affiche la popup de paiement, une fois le client identifie.
    / Renders the payment popup once the client is identified.

    LOCALISATION : laboutik/views.py

    On reutilise la popup de la vente normale (hx_display_type_payment.html).
    Le mode « client_identifie » ajoute en haut le nom du client et le detail
    des articles. Les tuiles de paiement sont les memes que pour une vente
    normale (partial/_tuiles_paiement.html).
    / Reuses the normal-sale popup in "client_identifie" mode: client name
    and article recap on top, the same payment tiles below.

    Deux cas particuliers :
    - La carte a deja ete scannee (tag_id) : CASHLESS paie tout de suite
      avec cette carte. Pas de deuxieme scan, pas de popup.
    - Le panier est gratuit (ex : billet a 0 €) : un seul bouton VALIDER.
      Il n'y a rien a encaisser.
    / Two special cases: card already scanned (CASHLESS pays at once),
    free cart (a single VALIDATE button).

    zone_de_recharge_du_client : dict de _contexte_de_la_zone_de_recharge_du_client(),
    ou None si la zone « Ajouter une recharge » n'est pas permise.
    / The "Add a top-up" zone data, or None when not allowed.

    Appelee par / Called by : PaiementViewSet.identifier_client()
    """
    # Les moyens de paiement sont recalcules par le serveur.
    # Si le point de vente est introuvable, on garde ceux recus du formulaire.
    # / Payment methods are recomputed server-side; fall back to the POST list.
    if point_de_vente is not None:
        moyens_paiement = _determiner_moyens_paiement(point_de_vente, articles_panier)
    else:
        moyens_paiement = moyens_paiement_du_post
    # Addition de table : especes, CB ou cheque seulement
    # / Table bill: cash, card or cheque only
    moyens_paiement = _moyens_d_une_addition_de_table(moyens_paiement, request.POST)

    # Le panier est gratuit si le total vaut 0 et qu'il contient au moins un article.
    # Ce calcul est fait par le serveur, jamais lu depuis le formulaire.
    # / The cart is free when the total is 0 and it holds at least one item.
    panier_est_gratuit = total_centimes == 0 and len(articles_panier) > 0

    articles_pour_recapitulatif = _construire_recapitulatif_articles(
        articles_panier,
        client_prenom,
        client_nom,
    )

    # Solde affiche du client : en euros ; pour un panier en points, le solde de
    # la carte dans la monnaie du panier (ce qui dira si la carte peut payer).
    # / Shown client balance: euros; for a points cart, the card balance in
    #   the cart's currency.
    symbole_du_solde_client = CURRENCY_DATA["symbol"]
    try:
        monnaie_du_panier = _monnaie_du_panier(articles_panier)
    except ValueError:
        monnaie_du_panier = None
    if monnaie_du_panier is not None and tag_id:
        symbole_du_solde_client = monnaie_du_panier.name
        client_solde = 0
        carte_du_client = CarteCashless.objects.filter(tag_id=tag_id).first()
        wallet_de_la_carte = None
        if carte_du_client is not None:
            if carte_du_client.user is not None and carte_du_client.user.wallet is not None:
                wallet_de_la_carte = carte_du_client.user.wallet
            else:
                wallet_de_la_carte = carte_du_client.wallet_ephemere
        if wallet_de_la_carte is not None:
            client_solde = (
                WalletService.obtenir_solde(
                    wallet=wallet_de_la_carte, asset=monnaie_du_panier
                )
                / 100
            )

    context = {
        "client_identifie": True,
        "currency_data": _currency_data_du_panier(articles_panier),
        "symbole_du_solde_client": symbole_du_solde_client,
        "total": total_centimes / 100,
        "moyens_paiement": moyens_paiement,
        "moyens_paiement_csv": ",".join(moyens_paiement),
        # Tuile OFFRIR pour le gerant (adhesion, billet offerts).
        # / GIFT tile for the manager (gifted membership, ticket).
        # Une addition de table s'offre aussi (MOYENS_D_UNE_ADDITION_DE_TABLE).
        # / A table bill can be gifted too.
        "mode_gerant": _panier_peut_etre_offert(articles_panier, request)
        and "gift" in _moyens_d_une_addition_de_table(["gift"], request.POST),
        # Pas de tuile « Partager » ici : un panier qui demande le client (recharge,
        # adhesion, billet) ne se partage pas (_raison_du_refus_du_partage).
        # / No "Share" tile: a cart that needs the client cannot be shared.
        "total_attendu_addition": _total_attendu_de_l_addition(
            request.POST, articles_panier
        ),
        "deposit_is_present": False,
        "comportement": "",
        "panier_a_recharges": panier_a_recharges,
        "panier_a_adhesions": panier_a_adhesions,
        "panier_a_billets": panier_a_billets,
        "panier_est_gratuit": panier_est_gratuit,
        "carte_deja_scannee": bool(tag_id),
        "user_email": client_email,
        "user_prenom": client_prenom,
        "user_nom": client_nom,
        "user_solde": client_solde,
        "tag_id": tag_id,
        "articles_pour_recapitulatif": articles_pour_recapitulatif,
        # Nouvelle cle a chaque affichage des moyens de paiement.
        # Voir _executer_avec_cle_idempotence().
        # / New key each time payment methods are shown.
        "cle_idempotence_paiement": uuid_module.uuid4(),
        # Zone « Ajouter une recharge » (None = cachee) et les champs caches des
        # recharges deja ajoutees, renvoyes hors bande dans #addition-form.
        # / "Add a top-up" zone (None = hidden) and its out-of-band hidden fields.
        "zone_de_recharge_du_client": zone_de_recharge_du_client,
    }
    return render(request, "laboutik/partial/hx_display_type_payment.html", context)


def _determiner_moyens_paiement(point_de_vente, articles_panier=None):
    """
    Détermine les moyens de paiement disponibles selon la config du PV et le panier.
    Determines available payment methods based on PV config and cart contents.

    LOCALISATION : laboutik/views.py

    RÈGLE MÉTIER : si le panier contient des recharges euros (RE), le paiement NFC
    est interdit. Une recharge en monnaie locale ne peut pas être payée en cashless.
    Les recharges cadeau (RC) et temps (TM) sont gratuites — elles ne bloquent pas le NFC.
    BUSINESS RULE: if the cart contains euro top-ups (RE), NFC payment is forbidden.
    A local currency top-up cannot be paid with cashless.
    Gift (RC) and time (TM) top-ups are free — they don't block NFC.

    RÈGLE MÉTIER : un panier en points ou en temps se paie uniquement par NFC.
    BUSINESS RULE: a points or time cart is paid only by NFC.

    :param point_de_vente: instance PointDeVente
    :param articles_panier: liste de dicts retournée par _extraire_articles_du_panier() (optionnel)
    :return: liste de codes moyens de paiement (ex: ["nfc", "espece", "carte_bancaire"])
    """
    # Un panier en points ou en temps se paie uniquement avec la carte du client :
    # c'est elle qui porte les points.
    # / A points or time cart is paid only with the customer's card.
    if articles_panier and _panier_est_en_points(articles_panier):
        return ["nfc"]

    moyens = []

    # NFC interdit uniquement si le panier contient des recharges PAYANTES (RE).
    # Les recharges gratuites (RC/TM) ne bloquent pas le NFC — elles sont auto-creditees.
    # / NFC forbidden only if cart contains PAID top-ups (RE).
    # Free top-ups (RC/TM) don't block NFC — they are auto-credited.
    panier_a_recharges_payantes = (
        articles_panier and _panier_contient_recharges_payantes(articles_panier)
    )
    if not panier_a_recharges_payantes:
        moyens.append("nfc")

    if point_de_vente.accepte_especes:
        moyens.append("espece")

    # Un retour de consigne rend de l'argent : on ne le rend qu'en especes ou sur la
    # carte du client. Ni carte bancaire ni cheque, quelle que soit la configuration du
    # point de vente — on ne rembourse pas un euro sur un terminal de paiement, et on ne
    # fait pas un cheque pour une consigne. Meme regle qu'en V1
    # (`LaBoutik/webview/static/webview/js/points_ventes.js` : 'espece|nfc').
    # / A deposit return gives money back: cash or the customer's card only. Never card
    #   terminal nor check, whatever the POS accepts. Same rule as V1.
    if articles_panier and _panier_contient_retour_consigne(articles_panier):
        # Le cashless n'est propose que si la monnaie a crediter est utilisable. Sinon
        # le paiement echouerait a coup sur, apres que le client a presente sa carte :
        # un bouton qui mene a un refus certain n'a pas a s'afficher.
        # / CASHLESS is offered only if the currency to credit is usable: otherwise the
        #   payment would fail for certain, after the customer tapped their card.
        asset_a_crediter, _raison_du_refus = _asset_de_retour_consigne(articles_panier)
        if asset_a_crediter is None and "nfc" in moyens:
            moyens.remove("nfc")
        return moyens

    if point_de_vente.accepte_carte_bancaire:
        moyens.append("carte_bancaire")

    if point_de_vente.accepte_cheque:
        moyens.append("CH")

    return moyens


def _valider_stock_panier(articles_panier):
    """
    Verifie que chaque produit du panier a un stock suffisant si son Stock
    interdit la vente hors stock (autoriser_vente_hors_stock=False).
    A appeler AVANT le transaction.atomic() de _creer_lignes_articles.
    / Checks that each cart product has enough stock if Stock blocks out-of-stock sale.
    Must be called BEFORE _creer_lignes_articles' transaction.atomic().

    LOCALISATION : laboutik/views.py

    IMPORTANT : on additionne TOUTES les lignes d'un meme produit.
    Un produit peut apparaitre sur plusieurs lignes du panier :
    - vrac : chaque saisie au pave cree une ligne (100g, puis encore 100g) ;
    - plusieurs tarifs du meme produit (ex : 25cl et 50cl sur le meme fut).
    Avant, chaque ligne etait comparee seule au stock : 100g + 100g passaient
    sur un stock de 100g, meme quand la vente hors stock etait interdite.
    / IMPORTANT: all lines of the same product are summed before comparing.

    Les articles d'une addition de table sortent du stock des la commande (leurs
    lignes sont ecrites par « Ajouter et envoyer »). Ceux de l'addition elle-meme
    (`deja_commande`) ne sont donc jamais controles : une table doit toujours
    pouvoir etre encaissee.
    / Table bill articles leave the stock when ordered; the bill's own articles
    are never checked.

    FLUX :
    1. Pour chaque ligne, calcule la quantite demandee et l'ajoute au total du produit.
    2. Pour chaque produit, compare le total au stock.

    :param articles_panier: liste de dicts retournee par _extraire_articles_du_panier()
    :return: liste de dicts {name, demande, disponible, unite}, un par produit en defaut.
             Liste vide = panier OK.
    """
    # --- 1. Total demande par produit ---
    # Cle : uuid du produit. Valeur : {"stock": Stock, "name": str, "demande": int}
    # / Key: product uuid. Value: stock, name and total requested quantity.
    total_demande_par_produit = {}

    for article in articles_panier:
        produit = article["product"]

        # Un retour de consigne n'est jamais bloqué par le stock : le client en
        # RAPPORTE un. Lui refuser sa consigne parce qu'il ne reste plus de gobelets
        # reviendrait à garder son argent.
        # / A deposit return is never blocked by stock: the customer is bringing one IN.
        if produit.methode_caisse == Product.RETOUR_CONSIGNE:
            continue

        if article.get("deja_commande", False):
            continue

        stock = stock_suivi_du_produit_ou_none(produit)
        if stock is None:
            # Pas de stock suivi pour ce produit, rien a verifier
            # / No tracked stock for this product, nothing to check
            continue

        if stock.autoriser_vente_hors_stock:
            # Vente hors stock autorisee : aucun blocage en amont
            # / Out-of-stock sale allowed: no upstream blocking
            continue

        # Calcule la quantite reellement demandee : poids/mesure ou contenance fixe
        # (meme regle que la decrementation dans _creer_lignes_articles)
        # / Compute actually requested quantity: weight/measure or fixed contenance
        weight_amount = article.get("weight_amount")
        if weight_amount:
            quantite_demandee = weight_amount  # ex : 350g pour les cacahuetes
        else:
            contenance = article["price"].contenance or 1
            quantite_demandee = article["quantite"] * contenance

        if produit.uuid not in total_demande_par_produit:
            total_demande_par_produit[produit.uuid] = {
                "stock": stock,
                "name": produit.name,
                "demande": 0,
            }
        total_demande_par_produit[produit.uuid]["demande"] += quantite_demandee

    # --- 2. Comparer chaque total au stock ---
    # / Compare each total to the stock
    # Le disponible : le stock reel moins ce que les ventes en attente reservent
    # (additions de table, ventes en pause). Leurs articles ne sont pas encore sortis
    # du stock, mais ils sont promis.
    # / Available: real stock minus what pending sales reserve.
    quantites_reservees = quantites_reservees_par_produit(
        list(total_demande_par_produit.keys())
    )
    erreurs = []
    for uuid_du_produit, total_du_produit in total_demande_par_produit.items():
        stock = total_du_produit["stock"]
        disponible = quantite_disponible_a_la_caisse(stock, quantites_reservees)

        if total_du_produit["demande"] > disponible:
            erreurs.append(
                {
                    "name": total_du_produit["name"],
                    "demande": total_du_produit["demande"],
                    "disponible": disponible,
                    "unite": stock.unite,
                }
            )

    return erreurs


def _formater_erreurs_stock(erreurs):
    """
    Formate la liste d'erreurs stock en message lisible pour le caissier.
    Utilise par les vues de paiement quand _valider_stock_panier renvoie des erreurs.
    / Formats stock error list into a readable message for the cashier.

    LOCALISATION : laboutik/views.py

    Une ligne par produit : "Biere : 3 dans le panier, 2 en stock".
    On ecrit "dans le panier" (et pas "demande") : c'est le TOTAL du panier
    pour ce produit, toutes lignes confondues. Les quantites sont lisibles
    (1.5 L, 800 g) grace a _formater_stock_lisible.
    Le retour a la ligne est affiche par .alerte-messages-texte (white-space: pre-line).
    / One line per product: "Beer: 3 in the cart, 2 in stock".

    :param erreurs: liste de dicts {name, demande, disponible, unite}
    :return: str formatee, prete pour msg_content de hx_messages.html
    """
    lignes_du_message = [str(_("Stock insuffisant — vente refusée."))]
    for erreur in erreurs:
        lignes_du_message.append(
            _("%(nom)s : %(au_panier)s dans le panier, %(en_stock)s en stock")
            % {
                "nom": erreur["name"],
                "au_panier": _formater_stock_lisible(erreur["demande"], erreur["unite"]),
                "en_stock": _formater_stock_lisible(
                    erreur["disponible"], erreur["unite"]
                ),
            }
        )
    return "\n".join(lignes_du_message)


def _taux_tva_de_la_ligne_de_caisse(produit, methode_db):
    """
    Le taux de TVA d'une ligne écrite par la caisse, en pour cent (Decimal).
    / The VAT rate of a line written by the register, in percent (Decimal).

    LOCALISATION : laboutik/views.py

    Le service de vente écrit le taux qu'on lui passe (`ajouter_article`) : la caisse
    le calcule ici. Le point 1 est propre à la ligne ; les points 2 à 4 sont la règle
    du produit, `taux_de_tva_du_produit` (laboutik/plan_comptable.py) :
    1. ligne offerte (FREE) ou en points / temps (NON_MONETAIRE) : 0, ce n'est pas une
       vente en argent. Une part payée en jetons cadeau (LOCAL_GIFT) garde le taux du
       produit : elle est hors TVA par sa `part_en_jetons` (= son argent), que la
       formule du service sort de la TVA (D8 bis) ;
    2. recharge (RE, RC) : 0. Une recharge est une dette envers le porteur de la carte,
       pas une vente taxée (D10) ;
    3. retour de consigne : le taux du produit consigne qu'il rembourse (le gobelet,
       `Product.consigne_remboursee`) : le retour annule la vente du gobelet, TVA
       comprise (D11) ;
    4. sinon : le taux du produit, ou à défaut le taux par défaut du lieu
       (`Configuration.vat_taxe`), jamais celui de la catégorie.
    / 0 for offered, points, top-ups; the cup's rate for a deposit return; otherwise
    the product's rate, else the venue default. A gift-token part keeps the product's
    rate: its token part takes it out of VAT.

    Sert aussi la tireuse (controlvanne/billing.py), le paiement QR, l'API v2.
    / Also used by the tap, the QR payment and API v2.

    :param produit: Product vendu
    :param methode_db: PaymentMethod de la ligne (valeur en base, ex. "CA", "NA")
    :return: Decimal
    """
    ligne_hors_tva_par_son_moyen = methode_db in (
        PaymentMethod.FREE,
        PaymentMethod.NON_MONETAIRE,
    )
    if ligne_hors_tva_par_son_moyen:
        return Decimal("0")

    # Points 2 à 4 : la règle de TVA du produit, partagée avec le catalogue de l'API.
    # `_extraire_articles_du_panier` a déjà refusé un retour sans consigne reliée.
    # / Points 2-4: the product's VAT rule, shared with the API catalogue.
    return taux_de_tva_du_produit(produit)


def _creer_lignes_articles(
    articles_panier,
    code_methode_paiement,
    asset_uuid=None,
    carte=None,
    wallet=None,
    uuid_transaction=None,
    point_de_vente=None,
    vente=None,
):
    """
    Crée ProductSold, PriceSold et LigneArticle pour chaque article du panier.
    Creates ProductSold, PriceSold and LigneArticle for each article in the cart.

    LOCALISATION : laboutik/views.py

    Cette fonction est appelée dans un bloc transaction.atomic() par les fonctions
    de paiement (_payer_par_carte_ou_cheque, _payer_en_especes, _rembourser_consigne_par_nfc,
    _executer_recharges, payer_commande).
    This function is called inside a transaction.atomic() block by the payment functions.

    DEUX FAÇONS D'ÉCRIRE UNE LIGNE :
    - `vente` donnée : c'est le cas de tous les chemins de la caisse. La ligne est un
      article de la vente, écrit par le service de vente (`ajouter_article`) avec ses
      montants entiers, sa vraie quantité et son prix unitaire
      (`_quantite_et_prix_unitaire_de_la_ligne`). Elle ne porte NI moyen, NI monnaie,
      NI carte, NI portefeuille (Q-H2) : ce sont les règlements de la vente qui disent
      comment elle a été payée. Elle garde l'identifiant du paiement (idempotence) et
      le point de vente. Le HT vient du service, la boucle HMAC ne le recalcule pas.
      L'appelant ajoute les règlements et encaisse la vente.
    - `vente` absente : plus aucun chemin de la caisse ne l'utilise. Seuls des tests
      existants appellent encore cette fonction sans vente (stock, billetterie,
      offerts). La ligne est alors créée directement (`LigneArticle.objects.create`),
      et son HT est calculé par la boucle HMAC.
      TODO : retirer cette branche avec l'ancien modèle (fiche H), et réécrire ces
      tests pour qu'ils passent une vente.
    / Two ways: with a sale (every register path), or a direct create, now used only by
    existing tests calling this function directly. TODO: remove that branch with the
    old model (sheet H) and rewrite those tests to pass a sale.

    :param articles_panier: liste de dicts retournée par _extraire_articles_du_panier()
    :param code_methode_paiement: code du moyen de paiement ("carte_bancaire", "espece", "CH", "nfc", "gift")
    :param asset_uuid: UUID de l'asset fedow_core ; posé seulement sur une ligne sans vente
    :param carte: CarteCashless ; posée seulement sur une ligne sans vente
    :param wallet: Wallet du client ; posé seulement sur une ligne sans vente
    :param uuid_transaction: identifiant du paiement, posé sur chaque ligne
    :param point_de_vente: PointDeVente d'origine (nullable, pour ventilation CA par PV)
    :param vente: la `Vente` EN_ATTENTE qui reçoit les articles, ou None (voir plus haut)
    :return: tuple (liste de LigneArticle créées, produits dont le stock est négatif)
    """
    methode_db = MAPPING_CODES_PAIEMENT.get(
        code_methode_paiement, PaymentMethod.UNKNOWN
    )

    # MODE ECOLE DESACTIVE — toute vente est une vente reelle.
    # / TRAINING MODE DISABLED — every sale is a real sale.
    #
    # Le mode ecole (LNE exigence 5) marquait ici les ventes d'une origine
    # distincte, pour les exclure des rapports comptables. Cette origine n'existe
    # pas dans `SaleOrigin` : l'activer levait une `AttributeError` et bloquait
    # tout encaissement au point de vente.
    # Le champ `mode_ecole` reste en base mais n'est plus propose dans l'admin.
    # Voir CHANGELOG/2026-07-22-mode-ecole-desactive.md.
    # / Training mode tagged sales with a separate origin to keep them out of the
    # accounting reports. That origin does not exist in SaleOrigin: enabling the
    # mode raised an AttributeError and blocked every sale at the register.
    sale_origin_pour_ligne = SaleOrigin.LABOUTIK

    lignes_creees = []

    # Accumulateur des produits dont le stock a été décrémenté.
    # On broadcastera la mise à jour via WebSocket après le commit.
    # / Accumulator of products whose stock was decremented.
    # We'll broadcast the update via WebSocket after commit.
    produits_stock_mis_a_jour = []

    # Accumulateur des produits dont le stock vient de passer en negatif.
    # Affiche en fin de paiement sur l'ecran de validation (give-back-box orange).
    # Ne contient que les produits avec autoriser_vente_hors_stock=True
    # (sinon la vente aurait ete bloquee en amont par _valider_stock_panier).
    # / Accumulator of products whose stock just went negative.
    # Shown at end of payment on validation screen (orange give-back-box).
    # Only contains products with autoriser_vente_hors_stock=True
    # (otherwise the sale would have been blocked upstream).
    produits_stock_negatif = []

    for article in articles_panier:
        # Article deja sur l'addition d'une table : sa ligne est dans la vente depuis
        # « Ajouter et envoyer » (_ecrire_les_lignes_dans_la_vente), son stock est deja
        # reserve. La reecrire doublerait la vente.
        # Especes, CB, cheque : rien a changer sur la ligne, le reglement suffit.
        # OFFRIR : la ligne deja ecrite devient entierement offerte (TVA 0, reglement
        # FREE), comme un article offert ecrit ici (services_vente).
        # / Article already on a table bill: never rewritten. GIFT makes its existing
        #   lines fully offered.
        if article.get("deja_commande", False) and vente is not None:
            if methode_db == PaymentMethod.FREE:
                taux_tva_offert = _taux_tva_de_la_ligne_de_caisse(
                    article["product"], methode_db
                )
                for ligne_deja_ecrite in _lignes_deja_ecrites_de_l_article(
                    vente, article
                ):
                    appliquer_le_paiement_a_un_article(
                        ligne_deja_ecrite,
                        taux_tva=taux_tva_offert,
                        offert_en_totalite=True,
                    )
            continue

        produit = article["product"]
        prix_obj = article["price"]
        quantite = article["quantite"]
        prix_centimes = article["prix_centimes"]
        weight_amount = article.get("weight_amount")

        # ProductSold : snapshot du produit au moment de la vente. Un seul par
        # produit, meme quand deux caisses le vendent en meme temps (verrou).
        # / ProductSold: product snapshot at the time of sale, one per product.
        product_sold = obtenir_ou_creer_produit_vendu(produit=produit, evenement=None)

        # PriceSold : photo du prix catalogue au moment de la vente.
        # On la cherche par (produit vendu, tarif, prix) : la billetterie en ligne cree une
        # photo PAR MONTANT (prix libre, code promo, prix modifie). Un meme tarif peut
        # donc avoir plusieurs photos, et le modele n'interdit pas les doublons :
        # chercher sans le prix, ou avec get(), leve MultipleObjectsReturned.
        # / PriceSold: catalogue price snapshot, looked up by (productsold, price, prix);
        # online sales create one per amount and duplicates are allowed.
        price_sold = PriceSold.objects.filter(
            productsold=product_sold,
            price=prix_obj,
            prix=prix_obj.prix,
        ).first()
        if price_sold is None:
            price_sold = PriceSold.objects.create(
                productsold=product_sold,
                price=prix_obj,
                prix=prix_obj.prix,
            )

        if vente is None:
            # Ligne sans vente : seuls des tests existants appellent encore cette
            # fonction sans vente (stock, billetterie, offerts). Elle garde ses
            # champs historiques (moyen, carte, monnaie…).
            # TODO : retirer cette branche avec l'ancien modèle (fiche H).
            # / Line without a sale: only existing tests still call this without a
            # sale; it keeps its historical fields. TODO: remove (sheet H).
            champs_historiques_de_la_ligne = {
                "sale_origin": sale_origin_pour_ligne,
                "payment_method": methode_db,
                "status": LigneArticle.VALID,
                "uuid_transaction": uuid_transaction,
                "point_de_vente": point_de_vente,
                # Champs NFC (optionnels, None pour espèces/CB)
                # NFC fields (optional, None for cash/CC)
                "asset": asset_uuid,
                "carte": carte,
                "wallet": wallet,
                "weight_quantity": weight_amount,
            }
            ligne = LigneArticle.objects.create(
                pricesold=price_sold,
                qty=quantite,
                amount=prix_centimes,
                **champs_historiques_de_la_ligne,
            )
        else:
            # La vraie quantité et le prix unitaire de la ligne : quantité réelle en kg
            # ou en litres au prix du kg / du litre pour une pesée (D15), quantité
            # négative au prix positif du gobelet pour un retour de consigne (D13).
            # Le service de vente reçoit des types exacts (int, Decimal), jamais un
            # `float` ni un texte.
            # / The line's real quantity and unit price (D15, D13), exact types.
            quantite_de_la_ligne, prix_unitaire_en_centimes = (
                _quantite_et_prix_unitaire_de_la_ligne(article)
            )
            prix_achat_en_centimes = int(produit.prix_achat)

            # Retour de consigne : le coût d'achat est celui du gobelet rendu
            # (`consigne_remboursee`), jamais celui du produit de retour. Le prix
            # d'achat reste POSITIF : c'est la quantité négative qui rend le coût
            # négatif (un gobelet rendu retire son coût de la marge, D21). Un gobelet
            # sans prix d'achat (0) donne un coût inconnu, comme pour tout article.
            # `_extraire_articles_du_panier` a déjà refusé un retour sans consigne reliée.
            # / Deposit return: the returned cup's purchase price, POSITIVE; the
            #   negative quantity makes the cost negative.
            if produit.methode_caisse == Product.RETOUR_CONSIGNE:
                produit_du_gobelet_rendu = produit.consigne_remboursee
                prix_achat_en_centimes = int(produit_du_gobelet_rendu.prix_achat)

            # OFFRIR (mode gérant) et recharge cadeau : l'article est entièrement
            # offert. Le service pose la part offerte et ajoute le règlement FREE.
            # / GIFT and gift top-up: fully offered; the service adds the FREE payment.
            article_offert_en_totalite = methode_db == PaymentMethod.FREE

            # La ligne d'une vente ne porte ni moyen, ni monnaie, ni carte, ni
            # portefeuille (Q-H2) : les règlements de la vente les portent.
            # / A sale's line carries no method, currency, card or wallet (Q-H2).
            # La ligne nait « creee » (O) : elle devient « validee » (V), et sort son
            # stock, a l'encaissement de la vente (laboutik/validation_des_lignes.py).
            # / The line is born CREATED; it becomes VALID, and takes its stock out,
            #   when the sale is settled.
            champs_de_la_ligne_de_la_vente = {
                "sale_origin": sale_origin_pour_ligne,
                "status": LigneArticle.CREATED,
                "uuid_transaction": uuid_transaction,
                "point_de_vente": point_de_vente,
                "weight_quantity": weight_amount,
            }

            ligne = ajouter_article(
                vente,
                pricesold=price_sold,
                quantite=quantite_de_la_ligne,
                prix_unitaire=prix_unitaire_en_centimes,
                taux_tva=_taux_tva_de_la_ligne_de_caisse(produit, methode_db),
                prix_achat=prix_achat_en_centimes,
                offert_en_totalite=article_offert_en_totalite,
                **champs_de_la_ligne_de_la_vente,
            )
        # --- Décrémentation stock inventaire ---
        # Seulement pour une ligne sans vente (appels directs de tests existants).
        # La ligne d'une vente sort son stock à l'encaissement
        # (laboutik/validation_des_lignes.py:valider_les_lignes_de_la_vente).
        # / Only for a line without a sale; a sale's line takes its stock out when
        #   the sale is settled.
        # Si le produit a un Stock suivi, on décrémente automatiquement.
        # Après décrémentation, on relit le stock depuis la DB
        # (F() ne met pas à jour l'instance en mémoire).
        # / If the product has a linked Stock, auto-decrement.
        # After decrement, re-read stock from DB (F() doesn't update in-memory instance).
        # None : pas de stock, ou stock non suivi (actif=False) — comportement normal
        # / None: no stock, or untracked stock — normal behavior
        stock_du_produit = stock_suivi_du_produit_ou_none(produit)

        # Un retour de consigne ne sort rien du stock : le gobelet REVIENT. Décrémenter
        # ici retirerait un gobelet de l'inventaire au moment même où le client en
        # rapporte un.
        # / A deposit return takes nothing out of stock: the cup COMES BACK.
        if produit.methode_caisse == Product.RETOUR_CONSIGNE:
            stock_du_produit = None

        if vente is not None:
            stock_du_produit = None

        if stock_du_produit is not None:
            if weight_amount:
                # Poids/mesure : la quantite saisie par le caissier remplace contenance x qty.
                # On décrémente la quantité saisie (ex: 350g), pas la contenance fixe.
                # / Weight/volume: cashier's entered quantity replaces contenance x qty.
                # We decrement the entered quantity (e.g. 350g), not the fixed contenance.
                stock_devenu_negatif = StockService.decrementer_pour_vente(
                    stock=stock_du_produit,
                    contenance=weight_amount,
                    qty=1,
                    ligne_article=ligne,
                )
            else:
                # Tarif classique : contenance fixe x quantite
                # / Standard price: fixed contenance x quantity
                stock_devenu_negatif = StockService.decrementer_pour_vente(
                    stock=stock_du_produit,
                    contenance=prix_obj.contenance,
                    qty=quantite,
                    ligne_article=ligne,
                )

            # Relire le stock depuis la DB pour avoir la quantité à jour
            # / Re-read stock from DB to get updated quantity
            stock_du_produit.refresh_from_db()

            # Si le stock vient de passer en negatif, prevenir le caissier
            # via une alerte sur l'ecran de validation de la vente.
            # Pas d'alerte si le stock est masque en caisse : l'alerte montre
            # la quantite, et revient a chaque vente tant que le stock est negatif.
            # / If stock just went negative, warn the cashier via an alert
            # on the sale validation screen. No alert when the stock is hidden.
            if stock_devenu_negatif and stock_du_produit.afficher_en_caisse:
                produits_stock_negatif.append(
                    {
                        "name": produit.name,
                        "quantite": stock_du_produit.quantite,
                        "unite": stock_du_produit.unite,
                    }
                )

            # Données du badge : même fonction pour tous les chemins (wsocket/broadcast.py)
            # / Badge data: same function for every path
            produits_stock_mis_a_jour.append(donnees_badge_stock(stock_du_produit))

        lignes_creees.append(ligne)

    # --- Chainage HMAC (conformite LNE exigence 8) ---
    # Calcule le total HT et le HMAC pour chaque ligne creee.
    # Le HMAC est chaine avec la ligne precedente.
    # / HMAC chaining (LNE compliance req. 8).
    # Computes HT and HMAC for each created line.
    config_laboutik = LaboutikConfiguration.get_solo()
    cle_hmac = config_laboutik.get_or_create_hmac_key()

    # Determiner le sale_origin pour la chaine HMAC
    # / Determine sale_origin for HMAC chain
    sale_origin_pour_chaine = SaleOrigin.LABOUTIK
    if lignes_creees:
        sale_origin_pour_chaine = lignes_creees[0].sale_origin

    previous_hmac_value = obtenir_previous_hmac(sale_origin=sale_origin_pour_chaine)

    for ligne_a_chainer in lignes_creees:
        if vente is None:
            # Ligne sans vente (appels directs de tests existants seulement).
            # TODO : retirer ce calcul avec la branche sans vente (fiche H).
            # / Line without a sale (direct test calls only). TODO: remove with the
            # no-sale branch (sheet H).
            # Calculer le HT (donnee elementaire LNE exigence 3)
            # / Compute HT (LNE req. 3 elementary data)
            # Le HT porte sur le TTC de la LIGNE (prix unitaire x quantite), pas sur
            # un seul article. Arrondi comme montant_ttc_centimes() des rapports
            # (0,5 -> 1, comme Round() de PostgreSQL).
            # / HT is computed on the LINE total (unit price x qty), not one item.
            ttc_de_la_ligne_centimes = int(
                Decimal(ligne_a_chainer.amount * ligne_a_chainer.qty).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )
            ligne_a_chainer.total_ht = calculer_total_ht(
                ttc_de_la_ligne_centimes, ligne_a_chainer.vat
            )

            # Chainer le HMAC avec la ligne precedente
            # / Chain HMAC with previous line
            ligne_a_chainer.previous_hmac = previous_hmac_value
            ligne_a_chainer.hmac_hash = calculer_hmac(
                ligne_a_chainer, cle_hmac, previous_hmac_value
            )
            ligne_a_chainer.save(
                update_fields=["total_ht", "hmac_hash", "previous_hmac"]
            )
        else:
            # Ligne écrite par le service de vente : son HT est DÉJÀ juste (arrondi
            # demi vers le haut, HT + TVA = net). On ne le recalcule PAS :
            # `calculer_total_ht` arrondit au pair (111 c à 20 % donnerait 92 au lieu
            # de 93). L'empreinte est écrite par `.update()`, jamais par un second
            # `save()` (qui relancerait la machine à statuts de la ligne).
            # / Written by the sale service: its HT is already right, NOT recomputed.
            #   The fingerprint is written by .update(), never by a second save().
            ligne_a_chainer.previous_hmac = previous_hmac_value
            ligne_a_chainer.hmac_hash = calculer_hmac(
                ligne_a_chainer, cle_hmac, previous_hmac_value
            )
            LigneArticle.objects.filter(pk=ligne_a_chainer.pk).update(
                hmac_hash=ligne_a_chainer.hmac_hash,
                previous_hmac=ligne_a_chainer.previous_hmac,
            )

        previous_hmac_value = ligne_a_chainer.hmac_hash

    # --- Broadcast WebSocket des badges stock mis à jour ---
    # on_commit() : le broadcast ne s'exécute qu'après le commit de la transaction.
    # Si la transaction rollback, le broadcast n'est jamais envoyé.
    # / WebSocket broadcast of updated stock badges.
    # on_commit(): broadcast only runs after transaction commit.
    if produits_stock_mis_a_jour:
        from django.db import transaction
        from wsocket.broadcast import broadcast_stock_update

        # Dédupliquer par product_uuid : ne garder que le dernier état
        # (si le panier contient 5x Biere, on a 5 entrées pour le même produit
        # mais seul l'état final compte pour l'affichage)
        # / Deduplicate by product_uuid: keep only the last state
        donnees_par_produit = {}
        for donnee in produits_stock_mis_a_jour:
            donnees_par_produit[donnee["product_uuid"]] = donnee
        donnees_a_broadcaster = list(donnees_par_produit.values())

        transaction.on_commit(lambda: broadcast_stock_update(donnees_a_broadcaster))

    return lignes_creees, produits_stock_negatif


def _lignes_deja_ecrites_de_l_article(vente, article):
    """
    Les lignes O d'une vente qui portent un article de l'addition (`deja_commande`).
    / The CREATED lines of a sale that carry a bill article.

    LOCALISATION : laboutik/views.py

    `services_table.articles_panier_de_l_addition` regroupe les articles de la table
    par (tarif, prix fige) : un meme article envoye en plusieurs fois est UN article
    du panier, mais plusieurs lignes dans la vente (une par envoi). On les retrouve
    par le tarif et le prix fige (le prix unitaire de la ligne, ou son total pour une
    pesee, dont la quantite de panier vaut 1).
    / Bill articles are grouped by (price, frozen price): one cart article can be
    several lines (one per send).

    :param vente: la Vente EN_ATTENTE de l'addition
    :param article: dict du panier, avec `deja_commande`
    :return: liste de LigneArticle, dans l'ordre d'ecriture
    """
    lignes_du_tarif = LigneArticle.objects.filter(
        vente=vente,
        status=LigneArticle.CREATED,
        pricesold__price=article["price"],
    ).order_by("datetime", "uuid")

    prix_fige_en_centimes = int(article["prix_centimes"])
    lignes_de_l_article = []
    for ligne in lignes_du_tarif:
        ligne_au_prix_fige = ligne.amount == prix_fige_en_centimes
        pesee_au_prix_fige = (
            bool(ligne.weight_quantity)
            and ligne.total_catalogue == prix_fige_en_centimes
        )
        if ligne_au_prix_fige or pesee_au_prix_fige:
            lignes_de_l_article.append(ligne)
    return lignes_de_l_article


def _appliquer_les_debits_a_l_article_deja_commande(vente, debits_de_l_article):
    """
    Pose les debits de la cascade NFC sur les lignes deja ecrites d'un article de
    l'addition : aucune ligne n'est creee.
    / Applies the NFC cascade debits to a bill article's already written lines.

    LOCALISATION : laboutik/views.py

    Les debits en monnaie locale, en monnaie du reseau, en especes ou en CB ne
    changent rien a la ligne : ce sont les reglements (ecrits par l'appelant) qui les
    portent. Seule la part en jetons cadeau (debits LG) est posee sur les lignes : elle
    est vendue hors TVA (D8 bis). Elle est repartie sur les lignes de l'article, dans
    l'ordre d'ecriture, sans depasser le total de chaque ligne.
    / Only the gift-token part changes the lines; it is spread over them, in order.

    GARDE : la somme des debits vaut le total des lignes de l'article, comme pour une
    ligne creee par la cascade. Sinon `EgaliteDeVenteRompue` : rien n'est ecrit.
    Une addition ne se paie pas en points : ses lignes sont en euros
    (`_refus_si_moyen_interdit_pour_une_table` le refuse avant tout debit).

    :param vente: la Vente EN_ATTENTE de l'addition
    :param debits_de_l_article: dict de `_creer_lignes_articles_cascade` (etape 1)
    """
    article = debits_de_l_article["article_dict"]
    if debits_de_l_article["paye_en_points"]:
        raise ValueError(
            f"Article « {article['product'].name} » de l'addition paye en points : "
            f"une addition de table est en euros."
        )

    lignes_de_l_article = _lignes_deja_ecrites_de_l_article(vente, article)
    total_des_lignes = 0
    for ligne in lignes_de_l_article:
        total_des_lignes += ligne.total_catalogue
    argent_debite_pour_l_article = debits_de_l_article["argent_debite"]
    if argent_debite_pour_l_article != total_des_lignes:
        raise EgaliteDeVenteRompue(
            f"Article « {article['product'].name} » de l'addition : "
            f"{argent_debite_pour_l_article} centimes debites pour "
            f"{total_des_lignes} centimes de lignes."
        )

    jetons_a_repartir = debits_de_l_article["argent_debite_en_jetons"]
    for ligne in lignes_de_l_article:
        part_en_jetons_de_la_ligne = min(jetons_a_repartir, ligne.total_catalogue)
        ligne_a_changer = (
            part_en_jetons_de_la_ligne != 0 or ligne.part_en_jetons != 0
        )
        if ligne_a_changer:
            appliquer_le_paiement_a_un_article(
                ligne,
                taux_tva=ligne.vat,
                part_en_jetons=part_en_jetons_de_la_ligne,
            )
        jetons_a_repartir -= part_en_jetons_de_la_ligne


def _creer_lignes_articles_cascade(
    lignes_pre_calculees,
    vente,
    uuid_transaction=None,
    point_de_vente=None,
):
    """
    Crée ProductSold, PriceSold et UNE LigneArticle par article, payé par la cascade.
    / Creates ProductSold, PriceSold and ONE LigneArticle per item paid by the cascade.

    LOCALISATION : laboutik/views.py

    Version « cascade » de _creer_lignes_articles(). Un article à 4 € payé 1 € de
    jetons cadeau + 3 € de monnaie locale produit UNE ligne (part en jetons 100) et
    deux règlements (écrits par l'appelant).
    / Cascade version of _creer_lignes_articles(): one line, two payments.

    UNE LIGNE PAR ARTICLE, quelle que soit la façon de payer :
    La cascade débite un article en un ou plusieurs morceaux (jetons cadeau, monnaie
    locale, monnaie du réseau, espèces ou CB du complément, 2ᵉ carte). Les débits d'un
    même article sont additionnés : l'article devient UNE ligne, écrite par le service
    de vente (`ajouter_article`), avec sa vraie quantité et son prix unitaire
    (`_quantite_et_prix_unitaire_de_la_ligne` : kg / litres au prix du kg / du litre
    pour une pesée). Son total catalogue vient de la formule du service. La part payée
    en jetons cadeau (débits LG) est la `part_en_jetons` de la ligne : une vente
    ordinaire, hors TVA (D8 bis). La ligne ne porte ni moyen, ni monnaie, ni carte, ni
    portefeuille (Q-H2) : l'appelant écrit un règlement par débit, puis encaisse la
    vente.
    GARDE : la somme des débits d'un article vaut son total catalogue. Sinon la caisse
    a débité autre chose que le prix de l'article : `EgaliteDeVenteRompue`, rien n'est
    écrit (l'appelant journalise un débit déjà fait sur un serveur distant).
    Appelants : paiement NFC seul, complément espèces / CB, 2ᵉ carte, table en NFC.
    / One line per item: the item's debits are summed; real quantity and unit price;
    catalogue total from the service formula; LG debits make the token part; no
    method / currency / card / wallet on the line. Guard: the item's debits equal its
    catalogue total.

    :param lignes_pre_calculees: liste de tuples, un par débit
        (article_dict, asset_ou_none, amount_centimes, payment_method_code)
    :param uuid_transaction: UUID partagé par toutes les lignes du paiement
    :param point_de_vente: PointDeVente d'origine (ventilation CA par PV)
    :param vente: la `Vente` EN_ATTENTE qui reçoit les lignes (obligatoire)
    :return: liste de toutes les LigneArticle créées
    """
    # --- MODE ECOLE DESACTIVE : toute vente est une vente reelle ---
    # / TRAINING MODE DISABLED: every sale is a real sale
    # Meme raison qu'en amont dans ce fichier : l'origine que le mode ecole
    # utilisait n'existe pas dans `SaleOrigin`.
    # / Same reason as earlier in this file: the origin training mode used does
    # not exist in SaleOrigin.
    sale_origin_pour_ligne = SaleOrigin.LABOUTIK

    # ------------------------------------------------------------------ #
    # Étape 1 : additionner les débits de chaque article
    # / Step 1: sum the debits of each item
    # ------------------------------------------------------------------ #
    # Un même article du panier (le même dictionnaire Python) revient une fois par
    # débit. On additionne, dans l'ordre du panier : tout l'argent débité pour lui,
    # la part débitée en jetons cadeau (LG), et s'il a été payé en points / temps.
    # / The same cart item (the same Python dict) comes once per debit: sum its money,
    # its gift-token part, and whether it was paid in points / time.
    debits_par_article = []
    for tuple_ligne in lignes_pre_calculees:
        article_dict, _asset_ou_none, amount_centimes, payment_method_code = tuple_ligne

        debits_de_cet_article = None
        for debits_deja_vus in debits_par_article:
            if debits_deja_vus["article_dict"] is article_dict:
                debits_de_cet_article = debits_deja_vus
        if debits_de_cet_article is None:
            debits_de_cet_article = {
                "article_dict": article_dict,
                "argent_debite": 0,
                "argent_debite_en_jetons": 0,
                "paye_en_points": False,
            }
            debits_par_article.append(debits_de_cet_article)

        debits_de_cet_article["argent_debite"] += int(amount_centimes)
        if payment_method_code == PaymentMethod.LOCAL_GIFT:
            debits_de_cet_article["argent_debite_en_jetons"] += int(amount_centimes)
        if payment_method_code == PaymentMethod.NON_MONETAIRE:
            debits_de_cet_article["paye_en_points"] = True

    toutes_les_lignes_creees = []

    # ------------------------------------------------------------------ #
    # Étape 2 : pour chaque article, ProductSold + PriceSold + UNE LigneArticle
    # / Step 2: for each item, ProductSold + PriceSold + ONE LigneArticle
    # ------------------------------------------------------------------ #
    for debits_de_l_article in debits_par_article:
        article_dict = debits_de_l_article["article_dict"]

        # Article deja sur l'addition : ses lignes existent (ecrites a la commande).
        # On n'en cree pas : on y pose seulement la part payee en jetons cadeau.
        # Elles ne sont pas chainees une 2e fois (etape 3) : elles le sont deja.
        # / Bill article: its lines exist; only the gift-token part is applied.
        if article_dict.get("deja_commande", False):
            _appliquer_les_debits_a_l_article_deja_commande(vente, debits_de_l_article)
            continue

        produit = article_dict["product"]
        prix_obj = article_dict["price"]
        weight_amount = article_dict.get("weight_amount")

        # ProductSold : snapshot du produit au moment de la vente. Un seul par
        # produit, meme quand deux caisses le vendent en meme temps (verrou).
        # / ProductSold: product snapshot at the time of sale, one per product.
        product_sold = obtenir_ou_creer_produit_vendu(produit=produit, evenement=None)

        # PriceSold : photo du prix catalogue au moment de la vente.
        # On la cherche par (produit vendu, tarif, prix) : la billetterie en ligne cree une
        # photo PAR MONTANT (prix libre, code promo, prix modifie). Un meme tarif peut
        # donc avoir plusieurs photos, et le modele n'interdit pas les doublons :
        # chercher sans le prix, ou avec get(), leve MultipleObjectsReturned.
        # / PriceSold: catalogue price snapshot, looked up by (productsold, price, prix);
        # online sales create one per amount and duplicates are allowed.
        price_sold = PriceSold.objects.filter(
            productsold=product_sold,
            price=prix_obj,
            prix=prix_obj.prix,
        ).first()
        if price_sold is None:
            price_sold = PriceSold.objects.create(
                productsold=product_sold,
                price=prix_obj,
                prix=prix_obj.prix,
            )

        # La vraie quantité et le prix unitaire de la ligne (kg / litres au prix du
        # kg / du litre pour une pesée, D15).
        # / The line's real quantity and unit price (D15 for a weighing).
        quantite_de_la_ligne, prix_unitaire_en_centimes = (
            _quantite_et_prix_unitaire_de_la_ligne(article_dict)
        )
        prix_achat_en_centimes = int(produit.prix_achat)

        # GARDE : l'argent débité pour cet article vaut son total catalogue (la
        # formule du service). Sinon la caisse n'invente pas de ligne : la vente
        # n'est pas écrite.
        # / GUARD: the money debited for this item equals its catalogue total.
        total_catalogue_de_l_article = calculer_montants_article(
            prix_unitaire=prix_unitaire_en_centimes,
            quantite=quantite_de_la_ligne,
            taux_tva=Decimal("0"),
        )["total_catalogue"]
        argent_debite_pour_l_article = debits_de_l_article["argent_debite"]
        if argent_debite_pour_l_article != total_catalogue_de_l_article:
            raise EgaliteDeVenteRompue(
                f"Article « {produit.name} » : {argent_debite_pour_l_article} "
                f"centimes débités pour un total catalogue de "
                f"{total_catalogue_de_l_article} centimes."
            )

        # Le taux de TVA : celui du produit, ou 0 pour un article payé en points /
        # temps (une vente en points n'est jamais mêlée à de l'argent). Les jetons
        # cadeau gardent le taux du produit : leur part (`part_en_jetons`) est sortie
        # de la TVA par la formule du service (D8 bis).
        # / VAT rate: the product's, or 0 for points / time.
        if debits_de_l_article["paye_en_points"]:
            moyen_pour_le_taux_de_tva = PaymentMethod.NON_MONETAIRE
        else:
            moyen_pour_le_taux_de_tva = None
        taux_tva_de_la_ligne = _taux_tva_de_la_ligne_de_caisse(
            produit, moyen_pour_le_taux_de_tva
        )

        # La ligne ne porte ni moyen, ni monnaie, ni carte, ni portefeuille (Q-H2) :
        # les règlements de la vente les portent. Elle garde l'identifiant du
        # paiement (idempotence), le point de vente et le poids saisi (le stock).
        # / No method, currency, card or wallet on the line (Q-H2).
        ligne = ajouter_article(
            vente,
            pricesold=price_sold,
            quantite=quantite_de_la_ligne,
            prix_unitaire=prix_unitaire_en_centimes,
            taux_tva=taux_tva_de_la_ligne,
            prix_achat=prix_achat_en_centimes,
            part_en_jetons=debits_de_l_article["argent_debite_en_jetons"],
            sale_origin=sale_origin_pour_ligne,
            # La ligne nait « creee » (O) : elle devient « validee » (V), et sort son
            # stock, a l'encaissement (laboutik/validation_des_lignes.py).
            # / Born CREATED; VALID, with its stock out, when the sale is settled.
            status=LigneArticle.CREATED,
            uuid_transaction=uuid_transaction,
            point_de_vente=point_de_vente,
            weight_quantity=weight_amount,
        )
        toutes_les_lignes_creees.append(ligne)

        # Le stock ne sort pas ici : il sort à l'encaissement de la vente
        # (laboutik/validation_des_lignes.py:valider_les_lignes_de_la_vente).
        # / Stock is not taken out here, but when the sale is settled.

    # ------------------------------------------------------------------ #
    # Étape 3 : Chaînage HMAC (conformité LNE exigence 8)
    # / Step 3: HMAC chaining (LNE compliance req. 8)
    # ------------------------------------------------------------------ #
    config_laboutik = LaboutikConfiguration.get_solo()
    cle_hmac = config_laboutik.get_or_create_hmac_key()

    # Déterminer le sale_origin pour la chaîne HMAC
    # / Determine sale_origin for HMAC chain
    sale_origin_pour_chaine = SaleOrigin.LABOUTIK
    if toutes_les_lignes_creees:
        sale_origin_pour_chaine = toutes_les_lignes_creees[0].sale_origin

    previous_hmac_value = obtenir_previous_hmac(sale_origin=sale_origin_pour_chaine)

    for ligne_a_chainer in toutes_les_lignes_creees:
        # Ligne écrite par le service de vente : son HT est DÉJÀ juste (arrondi demi
        # vers le haut, HT + TVA = net). On ne le recalcule PAS : `calculer_total_ht`
        # arrondit au pair (111 c à 20 % donnerait 92 au lieu de 93). L'empreinte est
        # écrite par `.update()`, jamais par un second `save()` (qui relancerait la
        # machine à statuts de la ligne).
        # / Written by the sale service: its HT is already right, NOT recomputed.
        #   The fingerprint is written by .update(), never by a second save().
        ligne_a_chainer.previous_hmac = previous_hmac_value
        ligne_a_chainer.hmac_hash = calculer_hmac(
            ligne_a_chainer, cle_hmac, previous_hmac_value
        )
        LigneArticle.objects.filter(pk=ligne_a_chainer.pk).update(
            hmac_hash=ligne_a_chainer.hmac_hash,
            previous_hmac=ligne_a_chainer.previous_hmac,
        )

        previous_hmac_value = ligne_a_chainer.hmac_hash

    return toutes_les_lignes_creees


def _contexte_newsletter_du_lieu(panier_a_adhesions):
    """
    Dit si le formulaire d'identification doit proposer la newsletter, et au nom de qui.
    / Tells whether the identification form offers the newsletter, and on whose behalf.

    LOCALISATION : laboutik/views.py

    La case n'apparait que si les deux conditions sont vraies :
    1. Le panier contient une adhesion. Seule l'adhesion porte le choix
       (Membership.newsletter). Sur un panier de billets seuls, la case ne ferait rien.
    2. Une cle Ghost ou Brevo est renseignee. C'est la meme regle que le formulaire
       d'adhesion en ligne (BaseBillet/views.py). On teste la presence reelle de la cle :
       un champ vide via l'admin vaut '' (pas None).
    / Shown only if the cart holds a membership AND a Ghost or Brevo key is set.

    :param panier_a_adhesions: bool, le panier contient au moins une adhesion.
        Les vues recoivent ce drapeau en texte ("True"/"False") : elles le convertissent
        en bool AVANT l'appel. Le texte "False" serait vrai dans un {% if %}.
    :return: dict a fusionner dans le contexte de hx_formulaire_identification_client.html
    """
    newsletter_branchee = bool(GhostConfig.get_solo().ghost_key) or bool(
        BrevoConfig.get_solo().api_key
    )
    newsletter_active = panier_a_adhesions is True and newsletter_branchee
    nom_du_lieu = ""
    if newsletter_active:
        nom_du_lieu = Configuration.get_solo().organisation or ""
    return {
        "newsletter_active": newsletter_active,
        "nom_du_lieu": nom_du_lieu,
    }


def _le_client_accepte_la_newsletter(request):
    """
    Lit le choix « Je veux recevoir des nouvelles » pose dans #addition-form.
    / Reads the "I want to receive news" choice stored in #addition-form.

    LOCALISATION : laboutik/views.py

    Le champ cache `newsletter_adhesion` est ajoute par
    hx_formulaire_identification_client.html, et retire entre deux ventes par
    addition.js:additionOublierLeClient(). Absent = pas d'inscription (opt-in explicite).
    / Hidden field added by the identification form, cleared between sales.
    Absent = no subscription (explicit opt-in).

    :param request: HttpRequest du paiement
    :return: bool
    """
    return request.POST.get("newsletter_adhesion", "") == "true"


def _creer_ou_renouveler_adhesion(
    user,
    product,
    price,
    contribution_value=None,
    first_name=None,
    last_name=None,
    newsletter=False,
):
    """
    Crée ou renouvelle une adhésion (Membership) pour un utilisateur.
    Creates or renews a membership for a user.

    LOCALISATION : laboutik/views.py

    Appelée dans le bloc atomic des fonctions de paiement pour les articles adhesion.
    Called inside the atomic block of payment functions for membership articles.

    - Si user est None (carte anonyme, pas d'email) → ne rien faire.
    - Si Membership existante pour ce (user, price) → renouveler.
    - Sinon → créer une nouvelle Membership.

    - If user is None (anonymous card, no email) → do nothing.
    - If existing Membership for this (user, price) → renew.
    - Otherwise → create a new Membership.

    L'échéance n'est PAS posée ici : l'appelant rattache l'adhésion à sa ligne de vente,
    puis appelle `_appliquer_les_effets_d_une_adhesion_vendue_en_caisse`, qui la pose
    (même code qu'en ligne). La poser aussi ici l'enregistrerait deux fois.
    / The deadline is NOT set here: the caller then calls
    `_appliquer_les_effets_d_une_adhesion_vendue_en_caisse`, which sets it (same code as
    online). Setting it here too would save it twice.

    :param user: TibilletUser ou None
    :param product: Product adhesion
    :param price: Price associé au product
    :param contribution_value: Decimal montant payé (prix libre). Si None, utilise price.prix.
    :param first_name: str prénom du membre (optionnel)
    :param last_name: str nom du membre (optionnel)
    :param newsletter: bool, le client a coche « Je veux recevoir des nouvelles ».
        Au renouvellement, un oui s'ajoute mais un non n'efface pas un oui donne avant.
        / Ticked "I want news". On renewal, a yes is added, a no never erases a past yes.
    :return: Membership ou None
    """
    if user is None:
        return None

    from django.utils import timezone as tz

    valeur_contribution = (
        contribution_value if contribution_value is not None else price.prix
    )

    # Chercher une Membership existante pour ce user + price
    # Find an existing Membership for this user + price
    membership_existante = (
        Membership.objects.filter(
            user=user,
            price=price,
        )
        .exclude(
            status__in=[Membership.CANCELED, Membership.ADMIN_CANCELED],
        )
        .first()
    )

    if membership_existante is not None:
        # Renouveler : mettre à jour la date de contribution. L'échéance est recalculée
        # ensuite, par les effets communs d'une adhésion payée.
        # / Renew: update the contribution date. The deadline is recalculated afterwards,
        # by the shared effects of a paid membership.
        membership_existante.last_contribution = tz.now()
        membership_existante.status = Membership.LABOUTIK
        membership_existante.contribution_value = valeur_contribution
        champs_a_mettre_a_jour = ["last_contribution", "status", "contribution_value"]
        if first_name:
            membership_existante.first_name = first_name
            champs_a_mettre_a_jour.append("first_name")
        if last_name:
            membership_existante.last_name = last_name
            champs_a_mettre_a_jour.append("last_name")
        if newsletter:
            membership_existante.newsletter = True
            champs_a_mettre_a_jour.append("newsletter")
        membership_existante.save(update_fields=champs_a_mettre_a_jour)
        return membership_existante

    # Créer une nouvelle Membership
    # Create a new Membership
    nouvelle_adhesion = Membership.objects.create(
        user=user,
        price=price,
        status=Membership.LABOUTIK,
        last_contribution=tz.now(),
        first_contribution=tz.now(),
        contribution_value=valeur_contribution,
        first_name=first_name or "",
        last_name=last_name or "",
        # Opt-in explicite, comme en ligne / Explicit opt-in, like online
        newsletter=newsletter,
    )
    return nouvelle_adhesion


def _appliquer_les_effets_d_une_adhesion_vendue_en_caisse(
    adhesion, ligne_qui_porte_l_adhesion
):
    """
    Applique à une adhésion vendue en caisse les mêmes effets qu'à une adhésion payée en
    ligne : échéance, rattachement au lieu, nom, facture par mail, newsletter, récompense.
    / Applies to a membership sold at the register the same effects as online: deadline,
    venue, name, invoice mail, newsletter, reward.

    LOCALISATION : laboutik/views.py

    Appelée DANS le bloc atomic du paiement, une fois par adhésion, APRÈS que l'adhésion
    est rattachée à sa ligne de vente. En cascade (plusieurs lignes pour une adhésion),
    on passe la ligne qui porte la clé `membership`.
    / Called INSIDE the payment atomic block, once per membership, AFTER it is linked to
    its sale line.

    FLUX :
    1. `appliquer_les_effets_d_une_adhesion_payee` (BaseBillet/triggers.py) écrit en
       base, dans la transaction : si la vente est annulée, ces écritures le sont aussi.
    2. `demander_les_taches_d_une_adhesion_payee` (BaseBillet/triggers.py) part en
       `on_commit`, APRÈS la validation en base : le worker Celery relit l'adhésion avec
       sa propre connexion, et ne la trouverait pas avant.
    Pas d'envoi à l'ancien LaBoutik : la caisse V2 ne parle pas à la caisse legacy.

    :param adhesion: Membership rendue par `_creer_ou_renouveler_adhesion`
    :param ligne_qui_porte_l_adhesion: LigneArticle rattachée à l'adhésion, ou None
    """
    from BaseBillet.triggers import (
        appliquer_les_effets_d_une_adhesion_payee,
        demander_les_taches_d_une_adhesion_payee,
    )

    # Sans ligne de vente, la récompense n'a rien à lire : aucun effet, on le signale.
    # / Without a sale line, the reward has nothing to read: no effect, report it.
    if ligne_qui_porte_l_adhesion is None:
        logger.error(
            f"Adhésion vendue en caisse {adhesion.uuid} : aucune ligne de vente ne la "
            f"porte. Aucun effet appliqué (échéance, facture, récompense)."
        )
        return

    appliquer_les_effets_d_une_adhesion_payee(adhesion)

    # Les paramètres de cette fonction sont propres à chaque appel : la fonction lambda
    # garde la bonne adhésion, même quand l'appelant boucle sur plusieurs adhésions.
    # / This function's parameters belong to each call: the lambda keeps the right
    # membership, even when the caller loops over several memberships.
    db_transaction.on_commit(
        lambda: demander_les_taches_d_une_adhesion_payee(
            adhesion, ligne_qui_porte_l_adhesion
        )
    )


def _fedow_a_deja_lie_la_carte(carte, user):
    """
    Demande a Fedow si cette carte appartient DEJA au wallet de ce membre.
    / Asks Fedow whether this card ALREADY belongs to this member's wallet.

    LOCALISATION : laboutik/views.py

    POURQUOI CE CONTROLE EXISTE : Fedow refuse `linkwallet_card_number` pour toute carte
    deja liee — y compris liee a CE membre (son serializer ne accepte que les cartes libres,
    `Card.objects.filter(user__isnull=True)`). Consequence : si Fedow traite la liaison mais
    que la reponse se perd (timeout), ou qu'une seconde caisse arrive apres, le refus
    suivant est un 400 DEFINITIF. Sans ce controle, on conclurait « Fedow refuse » et on ne
    fusionnerait jamais en local : Fedow dirait carte→membre, Lespass dirait carte anonyme,
    pour toujours. C'est exactement le bug qu'on repare.
    / Fedow rejects linkwallet_card_number for ANY already-linked card, including one linked
      to THIS member. Without this check, a lost response or a race would leave Fedow and
      Lespass permanently disagreeing.

    :param carte: CarteCashless scannee
    :param user: TibilletUser identifie (doit porter son wallet Fedow)
    :return: bool — True si Fedow rattache deja cette carte au wallet du membre.
    """
    if user.wallet is None:
        return False
    try:
        carte_chez_fedow = FedowAPI().NFCcard.card_tag_id_retrieve(carte.tag_id)
    except Exception as erreur_lecture:
        logger.warning(
            f"Verification post-echec impossible pour la carte {carte_courte(carte.tag_id)} : "
            f"{erreur_lecture}"
        )
        return False

    if not carte_chez_fedow:
        return False
    return f"{carte_chez_fedow.get('wallet_uuid')}" == f"{user.wallet.uuid}"


def _identifier_adherent(request, articles_panier, tag_id_de_la_carte=None):
    """
    Identifie le membre d'une adhesion. AUCUN appel reseau, AUCUNE ecriture.
    / Identifies the membership's member. NO network call, NO write.

    LOCALISATION : laboutik/views.py

    Separee de la declaration au reseau (`_declarer_adherent_au_reseau`) parce que les deux
    ne se placent pas au meme endroit : ce controle-ci doit tomber AVANT le moindre debit,
    pour ne pas prendre l'argent d'un client qu'on refusera d'inscrire ensuite. La
    declaration, elle, doit tomber le PLUS TARD possible, juste avant la transaction : une
    fois la carte liee sur le reseau, plus rien de faillible ne doit se produire.
    / Split from the network declaration because they belong at different places: this check
      must run BEFORE any debit, so we never take money from a customer we will then refuse
      to enroll. The declaration must run as LATE as possible.

    :param request: HttpRequest (pour lire le POST)
    :param articles_panier: liste de dicts de _extraire_articles_du_panier()
    :param tag_id_de_la_carte: la carte de l'adherent, si le champ `tag_id` du formulaire
        n'est pas elle : dans le complement, `tag_id` porte la 2e carte.
    :return: tuple (user, carte) — ou None si le panier ne contient pas d'adhesion
    :raises ValueError: identification impossible ; le message est destine au caissier.
    """
    articles_adhesion = [
        a for a in articles_panier if a["product"].categorie_article == Product.ADHESION
    ]
    if not articles_adhesion:
        return None

    user_adhesion = None
    carte_client = None

    # --- Identification 1 : la carte scannee ---
    # Si la carte porte deja un membre, c'est LUI l'adherent — l'email saisi ne peut pas
    # detourner une carte deja rattachee.
    # / A card already carrying a member wins: a typed email cannot hijack it.
    tag_id_client = tag_id_de_la_carte
    if tag_id_client is None:
        tag_id_client = request.POST.get("tag_id", "").upper().strip()
    if tag_id_client:
        # Appelée hors de tout bloc atomic : une carte inconnue en local peut être
        # rapatriée depuis l'ancien Fedow. Si elle ne l'est pas, on passe à l'email.
        # / Called outside any atomic block: the card may be fetched from the old Fedow.
        try:
            carte_client = trouver_ou_rapatrier_la_carte(tag_id_client)
            user_adhesion = carte_client.user
        except (CarteCashless.DoesNotExist, FedowInjoignable, CarteDUnLieuNonMigre) as carte_non_trouvee:
            logger.warning(
                f"Carte NFC {carte_courte(tag_id_client)} introuvable pour adhesion : {carte_non_trouvee}"
            )

    # --- Identification 2 : l'email saisi au comptoir ---
    # / The email typed at the counter.
    email_client = request.POST.get("email_adhesion", "").strip().lower()
    if email_client and user_adhesion is None:
        user_adhesion = get_or_create_user(email_client, send_mail=False)

    if user_adhesion is None:
        raise ValueError(_("Identification du membre obligatoire pour les adhesions"))

    return user_adhesion, carte_client


def _declarer_adherent_au_reseau(user_adhesion, carte_client, ip_du_client):
    """
    Declare le membre au reseau et lui rattache sa carte, AVANT le bloc atomic.
    / Declares the member to the network and attaches their card, BEFORE the atomic.

    LOCALISATION : laboutik/views.py

    APPELEE HORS de toute transaction, et ce n'est pas negociable. Elle fait des appels
    reseau : dans un bloc atomic, ils tiendraient un verrou DB pendant toute la latence, et
    un rollback ferait disparaitre le user local pendant que Fedow garde deja sa cle RSA —
    au retry, Fedow refuserait la nouvelle cle et cet email deviendrait indeclarable a vie.
    / Called OUTSIDE any transaction: it makes network calls. Inside an atomic they would
      hold a DB lock for the whole latency, and a rollback would drop a user whose RSA key
      Fedow already keeps — making that email undeclarable forever.

    A APPELER LE PLUS TARD POSSIBLE, juste avant la transaction : une fois la carte liee sur
    le reseau, toute sortie par exception laisserait les deux cotes en desaccord.
    / CALL AS LATE AS POSSIBLE: once the card is linked on the network, any exception would
      leave both sides disagreeing.

    :param user_adhesion: TibilletUser deja identifie par `_identifier_adherent`
    :param carte_client: CarteCashless scannee, ou None
    :param ip_du_client: str (adresse IP, pour l'audit)
    :return: dict {user, carte, fusion_locale_autorisee, avertissements}
    :raises ValueError: la vente doit etre refusee ; le message est destine au caissier.
    """
    from fedow_connect.services import declarer_wallet_user_a_fedow

    # --- Fedow est une dependance dure ---
    # Tous les lieux sont sur le reseau. Sans lui, on ne sait pas ou vit l'argent de la
    # carte : on refuse la vente plutot que de fabriquer un wallet local que Fedow ne
    # connaitra jamais.
    # / Fedow is a hard dependency. Without it we refuse the sale rather than making up a
    #   local wallet Fedow will never know.
    if not FedowConfig.get_solo().can_fedow():
        raise ValueError(_(
            "Ce lieu n'est pas connecte au reseau TiBillet : l'adhesion ne peut pas etre "
            "enregistree. Prevenez un administrateur."
        ))

    avertissements = []

    # La carte n'est a lier que si elle est encore anonyme.
    # / The card only needs linking if it is still anonymous.
    carte_a_lier = None
    if carte_client is not None and carte_client.user is None:
        carte_a_lier = carte_client

    # --- Anti-vol, en local, AVANT le reseau ---
    # Fedow ne refuse une seconde carte que si le wallet cible porte deja des jetons : un
    # membre au wallet vide passerait chez lui et serait refuse ici, et les deux cotes
    # divergeraient. On tranche donc en local, avant d'avoir rien envoye.
    # / Fedow only blocks a second card when the target wallet already holds tokens, so we
    #   decide locally before sending anything.
    if carte_a_lier is not None:
        user_a_deja_une_autre_carte = user_adhesion.cartecashless_set.exclude(
            pk=carte_a_lier.pk
        ).exists()
        if user_a_deja_une_autre_carte:
            avertissements.append(_(
                "Ce membre possede deja une carte : la carte scannee n'a pas ete rattachee. "
                "L'adhesion est bien enregistree."
            ))
            carte_a_lier = None

    # --- Declaration du membre au reseau ---
    # Seul appel qui transmet sa cle publique. Repare au passage un wallet local divergent.
    # / The only call carrying the member's public key; also repairs a diverging local wallet.
    try:
        declarer_wallet_user_a_fedow(
            user_adhesion, tenant=connection.tenant, ip=ip_du_client
        )
    except Exception as erreur_declaration:
        logger.error(
            f"Adhesion POS : declaration de {uuid_court(user_adhesion.pk)} a Fedow impossible : "
            f"{erreur_declaration}"
        )
        raise ValueError(_(
            "Le reseau TiBillet ne repond pas : l'adhesion n'a pas ete enregistree. "
            "Reessayez dans un instant."
        ))

    # --- Liaison de la carte chez Fedow ---
    # C'est Fedow qui absorbe le wallet ephemere de la carte dans celui du membre.
    # RIEN DE FAILLIBLE APRES CE POINT hors du bloc atomic : une fois la carte liee chez
    # Fedow, toute sortie par exception laisserait les deux cotes en desaccord.
    # / Fedow merges the card's ephemeral wallet into the member's. NOTHING FALLIBLE AFTER
    #   THIS POINT outside the atomic block.
    if carte_a_lier is not None:
        try:
            FedowAPI().NFCcard.linkwallet_card_number(
                user=user_adhesion, card_number=carte_a_lier.number
            )
        except Exception as erreur_liaison:
            if not _fedow_a_deja_lie_la_carte(carte_a_lier, user_adhesion):
                # REFUS METIER, pas une panne : le reseau connait deja cette carte sous un
                # autre proprietaire. On ne fusionne rien en local — sinon Lespass dirait
                # une chose et le reseau une autre — mais l'adhesion reste due, et elle n'a
                # pas besoin de portefeuille. Le solde de la carte ne bouge pas d'un centime
                # et reste recuperable par le parcours /qr/.
                # / BUSINESS REFUSAL, not an outage: the network already knows this card
                #   under another owner. Merge nothing locally, but the membership is still
                #   owed and needs no wallet. The card's balance stays untouched.
                logger.warning(
                    f"Adhesion POS : liaison de la carte {carte_courte(carte_a_lier.tag_id)} refusee "
                    f"par le reseau : {erreur_liaison}"
                )
                avertissements.append(_(
                    "Le reseau a refuse de rattacher cette carte a ce membre. L'adhesion "
                    "est bien enregistree, et le solde de la carte est intact."
                ))
                carte_a_lier = None
            else:
                # Le reseau avait DEJA lie la carte a ce membre (reponse perdue, ou seconde
                # caisse) : le refus est un faux negatif, la fusion locale doit avoir lieu.
                # / The network had ALREADY linked it to this member: false negative.
                logger.info(
                    f"Adhesion POS : carte {carte_courte(carte_a_lier.tag_id)} deja liee a "
                    f"{uuid_court(user_adhesion.pk)} sur le reseau, on poursuit la fusion locale."
                )

    return {
        "user": user_adhesion,
        "carte": carte_client,
        "fusion_locale_autorisee": carte_a_lier is not None,
        "avertissements": avertissements,
    }


def _declarer_l_adherent_du_complement(
    request,
    adherent_identifie,
    ip_du_client,
    message_d_incident_legacy,
    montant_debite_sur_le_reseau,
):
    """
    Declare l'adherent d'un complement au reseau, juste avant le bloc atomic.
    / Declares a complement's member to the network, right before the atomic block.

    LOCALISATION : laboutik/views.py

    Le FED des cartes est peut-etre deja debite, et ce debit ne s'annule pas. Si la
    declaration echoue apres lui, le caissier doit le savoir : l'adhesion n'existe pas,
    et relancer le paiement debiterait une 2e fois.
    / Card FED may already be debited, and that cannot be undone. If the declaration then
    fails, the cashier is told not to retry.

    APPELE PAR : _executer_paiement_complementaire (especes / CB, et 2e carte).

    :param adherent_identifie: tuple (user, carte) de _identifier_adherent
    :param ip_du_client: str
    :param message_d_incident_legacy: journal du debit reseau, vide sans debit
    :param montant_debite_sur_le_reseau: int, en centimes
    :return: tuple (adherent, reponse_de_refus), l'un des deux vaut None
    """
    user_adhesion, carte_adhesion = adherent_identifie
    try:
        adherent = _declarer_adherent_au_reseau(
            user_adhesion, carte_adhesion, ip_du_client
        )
    except ValueError as erreur_adherent:
        contexte_du_refus = {
            "action": "initUrlAddition();",
            "msg_type": "warning",
            "msg_content": f"{erreur_adherent}",
            "selector_bt_retour": "#messages",
        }
        if message_d_incident_legacy:
            logger.error(
                f"{message_d_incident_legacy} "
                f"Déclaration de l'adhérent au réseau refusée : {erreur_adherent}"
            )
            contexte_du_refus["msg_type"] = "error"
            contexte_du_refus["msg_content"] = _(
                "ATTENTION : le réseau a débité %(montant)s, mais l'adhésion "
                "n'a pas été enregistrée. Ne relancez pas le paiement : le client "
                "paierait ce montant une seconde fois. Prévenez un responsable du "
                "lieu pour régulariser."
            ) % {"montant": euros_a_la_francaise(montant_debite_sur_le_reseau)}
        reponse_de_refus = render(
            request,
            "laboutik/partial/hx_messages.html",
            contexte_du_refus,
            status=400,
        )
        return None, reponse_de_refus
    except Exception as erreur_imprevue_de_declaration:
        if message_d_incident_legacy:
            logger.error(
                f"{message_d_incident_legacy} Exception imprévue pendant la "
                f"déclaration de l'adhérent : {erreur_imprevue_de_declaration}"
            )
        raise
    return adherent, None


def _rattacher_la_carte_a_l_adherent(adherent, ip_du_client):
    """
    Fusionne le portefeuille ephemere de la carte dans celui de l'adherent.
    / Merges the card's ephemeral wallet into the member's.

    LOCALISATION : laboutik/views.py

    A APPELER DANS le bloc atomic, APRES les debits de la carte : ils s'appuient sur le
    portefeuille ephemere. Un refus ne bloque pas la vente : l'adhesion reste due, et
    l'ecran de succes previent le caissier.
    / Call INSIDE the atomic, AFTER the card debits. A refusal never blocks the sale.

    APPELE PAR : _executer_paiement_complementaire (especes / CB, et 2e carte).

    :param adherent: dict de _declarer_adherent_au_reseau
    :param ip_du_client: str
    """
    carte_de_l_adherent = adherent["carte"]
    if not adherent["fusion_locale_autorisee"] or carte_de_l_adherent is None:
        return
    try:
        CarteService.lier_a_user(
            qrcode_uuid=carte_de_l_adherent.uuid,
            user=adherent["user"],
            ip=ip_du_client,
        )
    except (
        CarteIntrouvable,
        CarteDejaLiee,
        UserADejaCarte,
        SoldeInsuffisant,
    ) as erreur_liaison:
        logger.warning(
            f"Adhesion POS complement : fusion locale de la carte "
            f"{carte_courte(carte_de_l_adherent.tag_id)} impossible : {erreur_liaison}"
        )
        adherent["avertissements"].append(_(
            "La carte n'a pas pu etre rattachee au membre. L'adhesion "
            "est bien enregistree, le solde de la carte est intact."
        ))


def _resoudre_adherent_hors_atomic(request, articles_panier):
    """
    Identifie le membre PUIS le declare au reseau, en une fois, AVANT le bloc atomic.
    / Identifies the member THEN declares them to the network, in one go, BEFORE the atomic.

    LOCALISATION : laboutik/views.py

    Utilisee par les paiements especes et CB, ou rien d'irreversible ne se produit entre les
    deux etapes : on peut donc les enchainer. Le paiement NFC, lui, les appelle SEPAREMENT —
    il debite le reseau (segment legacy) entre les deux, et ce debit ne se rembourse pas.
    / Used by the cash and card flows, where nothing irreversible happens between the two
      steps. The NFC flow calls them SEPARATELY: it debits the network in between, and that
      debit cannot be refunded.

    :param request: HttpRequest (pour lire le POST)
    :param articles_panier: liste de dicts de _extraire_articles_du_panier()
    :return: dict {user, carte, fusion_locale_autorisee, avertissements} ou None
    :raises ValueError: la vente doit etre refusee ; le message est destine au caissier.
    """
    adherent_identifie = _identifier_adherent(request, articles_panier)
    if adherent_identifie is None:
        return None

    user_adhesion, carte_client = adherent_identifie
    return _declarer_adherent_au_reseau(
        user_adhesion,
        carte_client,
        request.META.get("REMOTE_ADDR", "0.0.0.0"),
    )


def _creer_adhesions_depuis_panier(
    request, articles_panier, lignes_articles=None, adherent=None
):
    """
    Cree les Memberships pour les articles adhesion du panier (CB/especes).
    Rattache chaque Membership a sa LigneArticle correspondante (FK membership).
    Creates Memberships for membership articles in the cart (card/cash).
    Links each Membership to its corresponding LigneArticle (FK membership).

    LOCALISATION : laboutik/views.py

    Appelee DANS le bloc atomic des fonctions de paiement. Elle ne fait donc AUCUN appel
    reseau : le membre a deja ete identifie et declare par
    `_resoudre_adherent_hors_atomic`, qui tourne avant la transaction.
    / Called INSIDE the atomic block, so it makes NO network call: the member was already
      identified and declared by _resoudre_adherent_hors_atomic, which runs before it.

    L'adhesion est creee MEME si la carte n'a pas pu etre rattachee : une Membership n'a
    pas besoin de portefeuille. Le caissier est prevenu par un avertissement.
    / The membership is created EVEN IF the card could not be linked: a Membership needs no
      wallet. The cashier is warned instead.

    :param request: HttpRequest (pour lire prenom/nom)
    :param articles_panier: liste de dicts retournee par _extraire_articles_du_panier()
    :param lignes_articles: liste de LigneArticle creees par _creer_lignes_articles() (pour rattacher membership)
    :param adherent: dict rendu par _resoudre_adherent_hors_atomic()
    :return: liste de Membership creees
    """
    from decimal import Decimal

    articles_adhesion = [
        a for a in articles_panier if a["product"].categorie_article == Product.ADHESION
    ]
    if not articles_adhesion:
        return []

    if adherent is None:
        # Ne peut arriver que si un appelant a oublie de resoudre le membre avant l'atomic.
        # / Only happens if a caller forgot to resolve the member before the atomic.
        raise ValueError(_("Identification du membre obligatoire pour les adhesions"))

    user_adhesion = adherent["user"]
    carte_client = adherent["carte"]

    # --- Fusion locale : la carte devient celle du membre ---
    # On passe par `CarteService.lier_a_user`, le MEME service que le parcours web `/qr/` :
    # un seul chemin de liaison dans tout le projet. Il verrouille la ligne carte
    # (`select_for_update`), est idempotent, rattrape les adhesions anonymes de la carte,
    # et delegue la fusion des Tokens a `WalletService`.
    # / Same service as the web /qr/ path: one single linking path in the whole project.
    if adherent["fusion_locale_autorisee"] and carte_client is not None:
        try:
            CarteService.lier_a_user(
                qrcode_uuid=carte_client.uuid,
                user=user_adhesion,
                ip=request.META.get("REMOTE_ADDR", "0.0.0.0"),
            )
        except (
            CarteIntrouvable,
            CarteDejaLiee,
            UserADejaCarte,
            SoldeInsuffisant,
        ) as erreur_liaison:
            # Course entre deux caisses, ou solde qui bouge sous nos pieds. On ne fusionne
            # pas, mais l'adhesion reste due : elle est creee, et le caissier est prevenu.
            # / Race between two tills, or a balance moving under our feet. No merge, but
            #   the membership is still owed: create it and warn the cashier.
            logger.warning(
                f"Adhesion POS : fusion locale de la carte {carte_courte(carte_client.tag_id)} "
                f"impossible : {erreur_liaison}"
            )
            adherent["avertissements"].append(_(
                "La carte n'a pas pu etre rattachee au membre. L'adhesion est bien "
                "enregistree, le solde de la carte est intact."
            ))

    prenom = request.POST.get("prenom_adhesion", "").strip()
    nom = request.POST.get("nom_adhesion", "").strip()

    # Construire un index LigneArticle par product_uuid pour le rattachement
    # / Build a LigneArticle index by product_uuid for linking
    lignes_par_product = {}
    if lignes_articles:
        for ligne in lignes_articles:
            product_uuid = str(ligne.pricesold.productsold.product.uuid)
            lignes_par_product[product_uuid] = ligne

    memberships_creees = []
    for article in articles_adhesion:
        # Montant : prix libre (custom) ou prix standard
        # / Amount: free price (custom) or standard price
        custom_centimes = article.get("custom_amount_centimes")
        if custom_centimes is not None:
            contribution = Decimal(custom_centimes) / 100
        else:
            contribution = article["price"].prix

        membership = _creer_ou_renouveler_adhesion(
            user=user_adhesion,
            product=article["product"],
            price=article["price"],
            contribution_value=contribution,
            first_name=prenom,
            last_name=nom,
            newsletter=_le_client_accepte_la_newsletter(request),
        )

        # Rattacher la Membership a sa LigneArticle
        # / Link the Membership to its LigneArticle
        if membership:
            memberships_creees.append(membership)
            product_uuid = str(article["product"].uuid)
            ligne_correspondante = lignes_par_product.get(product_uuid)
            if ligne_correspondante:
                ligne_correspondante.membership = membership
                ligne_correspondante.save(update_fields=["membership"])
            _appliquer_les_effets_d_une_adhesion_vendue_en_caisse(
                membership, ligne_correspondante
            )

    return memberships_creees


def imprimante_du_terminal(user):
    """
    Renvoie l'imprimante ACTIVE du terminal qui fait la demande, ou None.
    / Returns the requesting terminal's ACTIVE printer, or None.

    LOCALISATION : laboutik/views.py

    C'est LA regle de resolution de l'impression : tout ce qu'un terminal imprime
    (ticket de vente, billet, recu de rechargement, ticket X, ticket Z) sort sur SON
    imprimante — celle qui est branchee sur l'appareil, pas sur celle d'un autre.

    POURQUOI PAS LE POINT DE VENTE : en festival, une vingtaine de tablettes encaissent
    sur le meme point de vente « Bar ». Faire porter l'imprimante par le point de vente
    ferait sortir chaque ticket sur les vingt tablettes a la fois.
    Voir TECH_DOC/SESSIONS/IMPRESSION/SPEC.md.

    Renvoie None dans quatre cas, tous legitimes — aucun n'est une erreur, on n'imprime
    simplement pas :
    - l'utilisateur n'est pas authentifie (chemin Api-Key : AnonymousUser) ;
    - c'est un humain en session admin, donc pas un terminal (il n'a pas de .terminal) ;
    - le terminal n'a pas d'imprimante configurée ;
    - son imprimante est desactivee.

    :param user: l'utilisateur de la requete (request.user)
    :return: laboutik.Printer, ou None
    """
    if not user or not user.is_authenticated:
        return None

    # getattr avec une valeur par defaut FONCTIONNE sur une relation inverse OneToOne
    # absente : Django leve RelatedObjectDoesNotExist, qui herite d'AttributeError.
    # / getattr with a default DOES work on a missing reverse OneToOne relation.
    terminal = getattr(user, 'terminal', None)
    if terminal is None:
        return None

    printer = terminal.printer
    if printer is None or not printer.active:
        return None

    return printer


def imprimer_billet(ticket, reservation, event, printer):
    """
    Lance l'impression asynchrone d'un billet via Celery.
    Si aucune imprimante n'est fournie, on log sans erreur.
    / Launches asynchronous ticket printing via Celery.
    If no printer is given, logs without error.

    LOCALISATION : laboutik/views.py

    :param ticket: BaseBillet.Ticket
    :param reservation: BaseBillet.Reservation
    :param event: BaseBillet.Event
    :param printer: laboutik.Printer, resolue par imprimante_du_terminal(). Peut etre None.
    """
    if printer is None:
        logger.info(
            f"[PRINT] Pas d'imprimante active sur ce terminal — "
            f"billet {ticket.uuid} non imprime"
        )
        return

    from laboutik.printing.formatters import formatter_ticket_billet
    from laboutik.printing.tasks import imprimer_async

    ticket_data = formatter_ticket_billet(ticket, reservation, event)

    imprimer_async.delay(
        str(printer.pk),
        ticket_data,
        connection.schema_name,
    )


def _creer_billets_depuis_panier(request, articles_panier, lignes_articles=None):
    """
    Cree les Reservation + Ticket pour les articles billet du panier.
    Rattache chaque Reservation a sa LigneArticle correspondante (FK reservation).
    / Creates Reservation + Ticket for ticket articles in the cart.
    Links each Reservation to its corresponding LigneArticle (FK reservation).

    LOCALISATION : laboutik/views.py

    DOIT etre appelee a l'interieur d'un bloc transaction.atomic().
    / MUST be called inside a transaction.atomic() block.

    FLUX :
    1. Filtre les articles avec est_billet=True
    2. Identifie le client (NFC tag_id OU email)
    3. Groupe les articles par event (1 Reservation par event)
    4. Pour chaque event : verrouille (select_for_update), verifie la jauge
    5. Cree Reservation + ProductSold + PriceSold + Ticket(status=NOT_SCANNED)
    6. Rattache la LigneArticle a la Reservation
    7. Appelle imprimer_billet() → Celery async (si imprimante configurée)

    DEPENDENCIES :
    - _creer_lignes_articles() doit etre appelee AVANT (pour les LigneArticle)
    - imprimer_billet() : lance impression async via Celery si PV a une imprimante

    :param request: HttpRequest (pour lire le POST : tag_id, email, moyen_paiement)
    :param articles_panier: liste de dicts retournee par _extraire_articles_du_panier()
    :param lignes_articles: liste de LigneArticle creees par _creer_lignes_articles()
    :return: liste de Reservation creees
    :raises ValueError: si client non identifie ou jauge pleine
    """
    from BaseBillet.models import Reservation, Ticket

    # Filtrer les articles billet du panier
    # / Filter ticket articles from the cart
    articles_billet = []
    for article in articles_panier:
        if article.get("est_billet", False):
            articles_billet.append(article)

    if not articles_billet:
        return []

    # --- Identifier le client ---
    # / Identify the client
    user_billet = None

    tag_id_client = request.POST.get("tag_id", "").upper().strip()
    if tag_id_client:
        try:
            carte_client = CarteCashless.objects.get(tag_id=tag_id_client)
            user_billet = carte_client.user
        except CarteCashless.DoesNotExist:
            logger.warning(f"Carte NFC {carte_courte(tag_id_client)} introuvable pour billetterie")

    email_client = request.POST.get("email_adhesion", "").strip().lower()
    if email_client and user_billet is None:
        user_billet = get_or_create_user(email_client, send_mail=False)

    if user_billet is None:
        raise ValueError(_("Identification du client obligatoire pour les billets"))

    prenom = request.POST.get("prenom_adhesion", "").strip()
    nom = request.POST.get("nom_adhesion", "").strip()

    # Le code du moyen de paiement pour les tickets
    # / Payment method code for tickets
    moyen_paiement_code = request.POST.get("moyen_paiement", "")
    methode_db = MAPPING_CODES_PAIEMENT.get(moyen_paiement_code, PaymentMethod.UNKNOWN)

    # --- Grouper les articles par event (1 Reservation par event) ---
    # / Group articles by event (1 Reservation per event)
    articles_par_event = {}
    for article in articles_billet:
        event = article.get("event")
        if event is None:
            logger.warning(f"Article billet sans event : {article['price'].name}")
            continue
        event_uuid = str(event.uuid)
        if event_uuid not in articles_par_event:
            articles_par_event[event_uuid] = {
                "event": event,
                "articles": [],
            }
        articles_par_event[event_uuid]["articles"].append(article)

    # --- Index des LigneArticle par product_uuid, pour le rattachement ---
    # Une LISTE par produit : un pass a une ligne par événement.
    # / A LIST per product: a pass has one line per event.
    lignes_par_product = {}
    if lignes_articles:
        for ligne in lignes_articles:
            product_uuid = str(ligne.pricesold.productsold.product.uuid)
            lignes_par_product.setdefault(product_uuid, []).append(ligne)

    reservations_creees = []

    for event_uuid, groupe in articles_par_event.items():
        event = groupe["event"]
        articles_event = groupe["articles"]

        # --- Verification atomique de la jauge ---
        # Verrouiller l'event pour eviter les race conditions sur la jauge.
        # / Lock the event to prevent race conditions on the gauge.
        event_locked = Event.objects.select_for_update().get(pk=event.pk)

        places_vendues = event_locked.valid_tickets_count()
        jauge_max = event_locked.jauge_max or 0

        # Nombre total de billets demandes pour cet event
        # / Total number of tickets requested for this event
        total_billets_demandes = 0
        for article_event in articles_event:
            total_billets_demandes += article_event["quantite"]

        # Verifier la jauge globale de l'event
        # / Check the event's global gauge
        if jauge_max > 0 and places_vendues + total_billets_demandes > jauge_max:
            raise ValueError(_("Evenement %(event)s complet") % {"event": event.name})

        # Verifier la jauge par tarif (Price.stock) si definie
        # / Check per-rate gauge (Price.stock) if defined
        for article in articles_event:
            price = article["price"]
            quantite = article["quantite"]
            if price.stock is not None and price.stock > 0:
                places_vendues_prix = Ticket.objects.filter(
                    reservation__event__pk=event.pk,
                    pricesold__price__pk=price.pk,
                    status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED],
                ).count()
                if places_vendues_prix + quantite > price.stock:
                    raise ValueError(
                        _("Plus de places pour le tarif %(tarif)s")
                        % {"tarif": price.name}
                    )

        # --- Creer la Reservation ---
        # / Create the Reservation
        reservation = Reservation.objects.create(
            user_commande=user_billet,
            event=event_locked,
            status=Reservation.VALID,
            to_mail=bool(email_client),
        )
        reservations_creees.append(reservation)

        # --- Creer les Tickets (1 par unite de quantite) ---
        # / Create Tickets (1 per unit of quantity)
        for article in articles_event:
            product = article["product"]
            price = article["price"]
            quantite = article["quantite"]

            # ProductSold avec event renseigne (contrairement aux ventes classiques)
            # / ProductSold with event set (unlike standard sales)
            product_sold = obtenir_ou_creer_produit_vendu(
                produit=product,
                evenement=event_locked,
            )

            # PriceSold : photo du prix catalogue, cherchee par (produit vendu, tarif, prix),
            # doublons possibles (une photo par montant vendu en ligne, code promo).
            # / PriceSold: catalogue price snapshot; duplicates are allowed.
            # Billet de pass : photo au prix de sa ligne, pour que Ticket.paid() rende la part
            # de cet événement et pas le pass entier.
            # / Pass ticket: snapshot at its line price, so Ticket.paid() returns its share.
            prix_du_billet = article.get("prix_dans_le_pass", price.prix)
            price_sold = PriceSold.objects.filter(
                productsold=product_sold,
                price=price,
                prix=prix_du_billet,
            ).first()
            if price_sold is None:
                price_sold = PriceSold.objects.create(
                    productsold=product_sold,
                    price=price,
                    prix=prix_du_billet,
                )

            identifiants_des_passes = article.get("identifiants_des_passes")
            if identifiants_des_passes is None:
                identifiants_des_passes = []
                for _numero_du_billet in range(quantite):
                    identifiants_des_passes.append(None)

            for numero_du_billet in range(quantite):
                ticket = Ticket.objects.create(
                    reservation=reservation,
                    pricesold=price_sold,
                    pass_vendu=identifiants_des_passes[numero_du_billet],
                    status=Ticket.NOT_SCANNED,
                    first_name=prenom or user_billet.first_name or "",
                    last_name=nom or user_billet.last_name or "",
                    sale_origin=SaleOrigin.LABOUTIK,
                    payment_method=methode_db,
                )
                imprimer_billet(
                    ticket, reservation, event_locked,
                    imprimante_du_terminal(request.user),
                )

            # Rattacher la LigneArticle a la reservation
            # / Link the LigneArticle to the reservation
            # Première ligne libre du produit au prix unitaire de l'article, sinon la
            # première ligne libre.
            # / First free line of the product at the article's unit price, else the first.
            product_uuid = str(product.uuid)
            lignes_libres_du_produit = lignes_par_product.get(product_uuid, [])
            ligne_correspondante = None
            for ligne_libre in lignes_libres_du_produit:
                if ligne_libre.amount == article["prix_centimes"]:
                    ligne_correspondante = ligne_libre
                    break
            if ligne_correspondante is None and lignes_libres_du_produit:
                ligne_correspondante = lignes_libres_du_produit[0]
            if ligne_correspondante:
                lignes_libres_du_produit.remove(ligne_correspondante)
                ligne_correspondante.reservation = reservation
                ligne_correspondante.save(update_fields=["reservation"])

    return reservations_creees


def _envoyer_billets_par_email(reservations):
    """
    Declenche l'envoi des billets par email via Celery pour chaque reservation
    qui a to_mail=True. DOIT etre appelee APRES le bloc transaction.atomic()
    pour eviter d'envoyer un email si le paiement est rollback.
    / Triggers ticket email sending via Celery for each reservation
    with to_mail=True. MUST be called AFTER the transaction.atomic() block
    to avoid sending an email if the payment is rolled back.

    LOCALISATION : laboutik/views.py

    :param reservations: liste de Reservation creees par _creer_billets_depuis_panier()
    """
    from BaseBillet.tasks import ticket_celery_mailer, webhook_reservation

    for reservation in reservations:
        # Webhook externe (notification a des systemes tiers)
        # / External webhook (notification to third-party systems)
        webhook_reservation.delay(str(reservation.pk))

        # Envoi email avec PDF billets (si email fourni)
        # Celery genere les PDF et envoie le mail.
        # / Email sending with PDF tickets (if email provided)
        # Celery generates PDFs and sends the email.
        if reservation.to_mail and reservation.user_commande.email:
            ticket_celery_mailer.delay(str(reservation.pk))


def _executer_recharges(
    articles_panier,
    wallet_client,
    carte_client,
    code_methode_paiement,
    ip_client,
    point_de_vente=None,
    vente=None,
    uuid_transaction=None,
):
    """
    Execute les recharges contenues dans le panier.
    Chaque article de recharge connait son Asset via product.asset (FK directe).
    / Executes top-ups in the cart.
    Each top-up article knows its Asset via product.asset (direct FK).

    LOCALISATION : laboutik/views.py

    DOIT etre appelee a l'interieur d'un bloc transaction.atomic().
    / MUST be called inside a transaction.atomic() block.

    :param articles_panier: liste de dicts (seulement les articles recharge)
    :param wallet_client: Wallet du client a crediter
    :param carte_client: CarteCashless du client
    :param code_methode_paiement: code du moyen de paiement ("espece", "carte_bancaire", "CH")
    :param ip_client: adresse IP de la requete
    :param point_de_vente: PointDeVente d'origine (renseigne sur les LigneArticle pour
        ventiler le CA par PV dans les rapports)
    / :param point_de_vente: Origin POS (set on LigneArticle for per-POS CA reports)
    :param vente: la `Vente` EN_ATTENTE du panier : les recharges sont des articles de
        la MEME vente que le reste du panier, hors chiffre d'affaires et TVA 0 (D10).
        Tous les chemins de la caisse passent une vente. None est transmis tel quel a
        `_creer_lignes_articles`, qui cree alors la ligne sans vente (sa branche sans
        vente, gardee pour des tests existants qui l'appellent directement).
        TODO : retirer None avec cette branche (fiche H).
    / :param vente: the cart's pending sale: top-ups are items of the SAME sale. Every
        register path passes one. None is forwarded to `_creer_lignes_articles` (its
        no-sale branch). TODO: remove None with that branch (sheet H).
    :param uuid_transaction: identifiant du paiement, pose sur les lignes de recharge
        comme sur les autres lignes du panier (le rejeu d'un double clic les retrouve)
    / :param uuid_transaction: payment id, set on the top-up lines too.
    :return: None
    """
    tenant_courant = connection.tenant
    ip_client_str = ip_client or "0.0.0.0"

    # Regrouper les articles par Asset pour faire une seule transaction par Asset
    # / Group articles by Asset to make one transaction per Asset
    articles_par_asset = {}
    for article in articles_panier:
        asset = article["product"].asset
        if asset is None:
            logger.warning(
                f"Product de recharge '{article['product'].name}' sans Asset — ignore"
            )
            continue
        if asset.uuid not in articles_par_asset:
            articles_par_asset[asset.uuid] = {
                "asset": asset,
                "articles": [],
            }
        articles_par_asset[asset.uuid]["articles"].append(article)

    for groupe in articles_par_asset.values():
        asset = groupe["asset"]
        articles_du_groupe = groupe["articles"]

        total_centimes = _calculer_total_panier_centimes(articles_du_groupe)

        # Determiner le moyen de paiement pour la LigneArticle
        # Les recharges cadeau (RC) et temps (TM) sont toujours gratuites,
        # quel que soit le moyen de paiement choisi par le caissier.
        # / Determine payment method for LigneArticle.
        # Gift (RC) and time (TM) top-ups are always free.
        methode_du_groupe = articles_du_groupe[0]["product"].methode_caisse
        est_recharge_gratuite = methode_du_groupe in METHODES_RECHARGE_GRATUITES
        code_methode_pour_ligne = (
            "gift" if est_recharge_gratuite else code_methode_paiement
        )

        TransactionService.creer_recharge(
            sender_wallet=asset.wallet_origin,
            receiver_wallet=wallet_client,
            asset=asset,
            montant_en_centimes=total_centimes,
            tenant=tenant_courant,
            ip=ip_client_str,
        )
        _creer_lignes_articles(
            articles_du_groupe,
            code_methode_pour_ligne,
            asset_uuid=asset.uuid,
            carte=carte_client,
            wallet=wallet_client,
            uuid_transaction=uuid_transaction,
            point_de_vente=point_de_vente,
            vente=vente,
        )


def _panier_du_formulaire_a_des_articles(donnees_post):
    """
    Vrai si #addition-form porte au moins un article du panier (champ repid-*).
    / True if #addition-form carries at least one cart article.

    :param donnees_post: request.POST
    :return: bool
    """
    for nom_du_champ in donnees_post.keys():
        if nom_du_champ.startswith("repid-"):
            return True
    return False


def _addition_de_table_postee(donnees_post):
    """
    La table postee par #addition-form, et la vente de son addition.
    / The table posted by #addition-form, and its bill's sale.

    LOCALISATION : laboutik/views.py

    Le champ id_table de #addition-form (cotton/addition.html) est rempli quand
    une table est choisie. Sans table, ou sans addition en attente : (table, None).

    :param donnees_post: request.POST
    :return: tuple (Table ou None, Vente EN_ATTENTE ou None)
    """
    id_table = donnees_post.get("id_table", "")
    if not id_table:
        return None, None
    try:
        table = Table.objects.get(uuid=id_table)
    except (Table.DoesNotExist, ValueError, DjangoValidationError):
        return None, None
    return table, vente_de_l_addition_de_la_table(table)


# Code du moyen passe a _creer_lignes_articles pour les lignes d'une commande de table.
# Une ligne d'une vente ne porte pas de moyen (ce sont les reglements qui le disent) :
# le code ne sert qu'a la regle de TVA, qui ne distingue que l'offert (FREE). Les
# lignes sont ecrites au prix catalogue, comme vendues : un OFFRIR au paiement les
# rend offertes ensuite (services_vente.appliquer_le_paiement_a_un_article).
# / Method code for table order lines: only drives the VAT rule (FREE or not).
CODE_DES_LIGNES_D_UNE_COMMANDE_DE_TABLE = "espece"

# Les moyens qui paient une addition de table. La carte cashless et OFFRIR posent des
# montants SUR les lignes deja ecrites (part en jetons cadeau, part offerte), au
# paiement : c'est permis tant que la vente est en attente, sans numero ni empreinte
# (D18 : on chaine la vente, pas les lignes). Voir `appliquer_le_paiement_a_un_article`.
# Le partage d'une addition a ses propres moyens (services_addition_partagee).
# / Methods that pay a table bill. Cashless and GIFT set amounts on the existing lines
# at payment: allowed while the sale is pending.
MOYENS_D_UNE_ADDITION_DE_TABLE = ("espece", "carte_bancaire", "CH", "nfc", "gift")


def _ecrire_les_lignes_dans_la_vente(
    vente, articles_du_panier, point_de_vente, uuid_de_l_envoi
):
    """
    Ecrit les lignes d'un panier dans une vente EN_ATTENTE, au statut O.
    / Writes a cart's lines into a PENDING sale, as CREATED.

    LOCALISATION : laboutik/views.py

    Une ligne par article, au prix du panier, au code des lignes d'une commande (la
    TVA d'une vente, pas de moyen sur la ligne). `uuid_transaction` = `uuid_de_l_envoi` :
    on retrouve les lignes d'un envoi. Le stock n'est pas sorti, seulement reserve : les
    pastilles des caisses sont mises a jour apres le commit.
    / One line per item, CREATED. Stock reserved, badges refreshed after commit.

    A appeler DANS la transaction qui a ouvert ou verrouille la vente.

    Appelee par / Called by : CommandeViewSet._ajouter_le_panier_et_envoyer (table),
    PartageViewSet._payer_une_part (1re part d'une addition du comptoir),
    VentesEnPauseViewSet.mettre_en_pause (pause)

    :param vente: `Vente` EN_ATTENTE
    :param articles_du_panier: liste de dicts au format du panier
    :param point_de_vente: `PointDeVente` de la caisse
    :param uuid_de_l_envoi: uuid commun aux lignes de cet envoi
    """
    _creer_lignes_articles(
        articles_du_panier,
        CODE_DES_LIGNES_D_UNE_COMMANDE_DE_TABLE,
        uuid_transaction=uuid_de_l_envoi,
        point_de_vente=point_de_vente,
        vente=vente,
    )
    prevenir_les_caisses_du_stock_reserve(
        [article["product"] for article in articles_du_panier]
    )


def _moyens_d_une_addition_de_table(moyens_paiement, donnees_post):
    """
    Les moyens proposes, limites a especes, CB et cheque si une table a une addition.
    / The offered methods, limited to cash, card and cheque when a table has a bill.

    LOCALISATION : laboutik/views.py

    Voir MOYENS_D_UNE_ADDITION_DE_TABLE. Sans addition de table : la liste telle quelle.

    Appelee par / Called by : moyens_paiement(), _rendre_popup_paiement_client_identifie()

    :param moyens_paiement: liste des codes proposes (_determiner_moyens_paiement)
    :param donnees_post: request.POST
    :return: liste de codes
    """
    _table, vente_de_l_addition = _addition_de_table_postee(donnees_post)
    if vente_de_l_addition is None:
        return moyens_paiement
    moyens_de_l_addition = []
    for code_du_moyen in moyens_paiement:
        if code_du_moyen in MOYENS_D_UNE_ADDITION_DE_TABLE:
            moyens_de_l_addition.append(code_du_moyen)
    return moyens_de_l_addition


def _refus_si_moyen_interdit_pour_une_table(request, code_du_moyen, panier_gratuit=False):
    """
    Refuse un moyen qui ne paie pas une addition de table.
    / Refuses a method that cannot pay a table bill.

    LOCALISATION : laboutik/views.py

    Les tuiles ne proposent pas ces moyens pour une table
    (_moyens_d_une_addition_de_table). Cette garde arrete un POST force, avant toute
    ecriture et tout debit de carte.
    Exception : une addition a 0 € se valide avec le bouton VALIDER du panier gratuit
    (moyen « gift »). Rien n'est offert : il n'y a rien a encaisser, aucune ligne ne
    change. Sans elle, la table ne se libererait jamais.
    / Exception: a 0 € bill is validated with the free-cart button ("gift").

    Le cashless est refuse pour une addition qui contient un article en points ou en
    temps : ses lignes sont ecrites dans une vente en euros a la commande, et une
    vente en points n'est jamais melee a de l'argent (D4 du chantier 04).
    / Cashless is refused for a bill holding a points / time item.

    Appelee par / Called by : _executer_paiement(), _executer_paiement_complementaire()

    :param request: POST de #addition-form
    :param code_du_moyen: code du moyen recu ("nfc", "gift"...)
    :param panier_gratuit: True si le total recalcule par le serveur vaut 0
    :return: reponse d'erreur, ou None
    """
    table, vente_de_l_addition = _addition_de_table_postee(request.POST)
    if vente_de_l_addition is None:
        return None

    message_de_refus = None
    if code_du_moyen == "nfc":
        for article_de_l_addition in articles_panier_de_l_addition(table):
            if _tarif_est_en_points(article_de_l_addition["price"]):
                message_de_refus = _(
                    "Cette table a un article en points : elle ne se paie pas en "
                    "cashless."
                )
                break
    elif code_du_moyen not in MOYENS_D_UNE_ADDITION_DE_TABLE:
        if not (code_du_moyen == "gift" and panier_gratuit):
            message_de_refus = _(
                "Une table se paie en espèces, CB, chèque, cashless, ou s'offre."
            )

    if message_de_refus is None:
        return None
    context_erreur = {
        "action": "initUrlAddition();",
        "msg_type": "warning",
        "msg_content": message_de_refus,
        "selector_bt_retour": "#messages",
    }
    return render(
        request, "laboutik/partial/hx_messages.html", context_erreur, status=400
    )


def _articles_du_panier_et_de_l_addition(
    donnees_post, point_de_vente, recharge_permise=False
):
    """
    Les articles a encaisser : le panier, plus l'addition de la table s'il y en a une.
    / The articles to collect: the cart, plus the table bill if any.

    LOCALISATION : laboutik/views.py

    Avec une table choisie, les touches de paiement encaissent TOUT ce que la
    table doit : ses commandes non payees (services_table.py) et le panier en
    cours. Sans table, c'est exactement `_extraire_articles_du_panier`.

    Appelee par / Called by : moyens_paiement(), _executer_paiement(),
    _executer_paiement_complementaire()

    :param donnees_post: request.POST
    :param point_de_vente: PointDeVente
    :param recharge_permise: transmis tel quel a `_extraire_articles_du_panier`
        (True seulement si le responsable est en mode recharge,
        voir _le_responsable_peut_recharger)
    :return: liste de dicts au format de `_extraire_articles_du_panier`
    :raises ValueError: comme `_extraire_articles_du_panier`
    """
    articles_du_panier = _extraire_articles_du_panier(
        donnees_post, point_de_vente, recharge_permise=recharge_permise
    )

    table, vente_de_l_addition = _addition_de_table_postee(donnees_post)
    if vente_de_l_addition is None:
        return articles_du_panier

    # Addition en cours de partage : des parts sont deja payees. Le total des
    # articles n'est plus ce qu'il reste a payer, et ces chemins ne savent pas
    # deduire les parts. Elle se termine depuis l'ecran de partage (PartageViewSet).
    # / Bill being shared: these paths cannot deduct paid parts.
    if montants_du_partage_de_la_vente(vente_de_l_addition)["deja_paye_centimes"] != 0:
        raise ValueError(
            _(
                "Cette addition est en cours de partage : terminez-la depuis "
                "l'écran « Partager »."
            )
        )

    articles_a_encaisser = articles_panier_de_l_addition(table)
    for article_du_panier in articles_du_panier:
        articles_a_encaisser.append(article_du_panier)
    return articles_a_encaisser


def _total_attendu_de_l_addition(donnees_post, articles_panier):
    """
    Le total annonce au caissier, si la table a une addition, sinon "".
    / The total shown to the cashier if the table has a bill, otherwise "".

    LOCALISATION : laboutik/views.py

    Pose dans #addition-form par hx_display_type_payment.html. payer() le compare
    au total recalcule (`_refus_si_l_addition_a_change`).

    :param donnees_post: request.POST
    :param articles_panier: liste de `_articles_du_panier_et_de_l_addition`
    :return: total en centimes (int), ou ""
    """
    _table, vente_de_l_addition = _addition_de_table_postee(donnees_post)
    if vente_de_l_addition is None:
        return ""
    return _calculer_total_panier_centimes(articles_panier)


def _refus_si_l_addition_a_change(request, articles_panier):
    """
    Refuse le paiement si l'addition n'est plus celle annoncee au caissier.
    / Refuses the payment if the bill is no longer the one shown to the cashier.

    LOCALISATION : laboutik/views.py

    Un autre terminal peut ajouter un article pendant que les moyens de paiement sont
    ouverts. Le caissier a alors passe l'ancien montant au TPE : enregistrer le
    nouveau total fausserait la caisse. Le champ est obligatoire avec une addition.
    Toucher Retour recharge l'ecran de la table, avec le bon total.

    Appelee par / Called by : _executer_paiement(), _executer_paiement_complementaire()

    :param request: POST de #addition-form
    :param articles_panier: liste de `_articles_du_panier_et_de_l_addition`
    :return: reponse d'erreur, ou None si le total est le bon
    """
    total_actuel = _total_attendu_de_l_addition(request.POST, articles_panier)
    if total_actuel == "":
        return None

    total_annonce_brut = request.POST.get("total_attendu_addition", "")
    if total_annonce_brut == str(total_actuel):
        return None

    message_du_refus = _("L'addition a changé : encaissez le nouveau total.")
    if total_annonce_brut.isdigit():
        message_du_refus = _(
            "L'addition a changé : %(ancien)s → %(nouveau)s. Encaissez le nouveau total."
        ) % {
            "ancien": euros_a_la_francaise(int(total_annonce_brut)),
            "nouveau": euros_a_la_francaise(total_actuel),
        }

    context_erreur = {
        "action": "window.location.reload();",
        "msg_type": "warning",
        "msg_content": message_du_refus,
        "selector_bt_retour": "#messages",
    }
    return render(
        request, "laboutik/partial/hx_messages.html", context_erreur, status=400
    )


def _refus_si_des_articles_restent_a_envoyer(request, articles_panier, point_de_vente):
    """
    Refuse l'encaissement si des articles de la table n'ont pas ete envoyes.
    / Refuses the payment if some of the table's articles were not sent.

    LOCALISATION : laboutik/views.py

    Un article paye sans etre envoye ne partirait jamais en cuisine. Cela vaut pour
    l'addition et pour le panier en cours. Les articles sans preparation (categorie
    sans imprimante pour ce point de vente) ne comptent pas.

    Appelee par / Called by : moyens_paiement(), _executer_paiement(),
    _executer_paiement_complementaire()

    :param request: POST de #addition-form
    :param articles_panier: liste de `_articles_du_panier_et_de_l_addition`
    :param point_de_vente: `PointDeVente` de la caisse (il choisit les imprimantes)
    :return: reponse d'erreur, ou None si rien ne reste a envoyer
    """
    table, _vente_de_l_addition = _addition_de_table_postee(request.POST)
    if table is None:
        return None

    message_du_refus = None
    for article_du_panier in articles_panier:
        article_du_panier_en_cours = not article_du_panier.get("deja_commande", False)
        if article_du_panier_en_cours and produit_demande_une_preparation(
            article_du_panier["product"], point_de_vente
        ):
            message_du_refus = _(
                "Ajoutez le panier à la table et envoyez-le avant d'encaisser."
            )
            break

    if message_du_refus is None:
        return None

    context_erreur = {
        "action": "window.location.reload();",
        "msg_type": "warning",
        "msg_content": message_du_refus,
        "selector_bt_retour": "#messages",
    }
    return render(
        request, "laboutik/partial/hx_messages.html", context_erreur, status=400
    )


def _total_de_l_addition_lu(articles_panier):
    """
    Le total des articles de l'addition lus par le paiement, sans le panier en cours.
    / The total of the bill articles read by the payment, without the current cart.

    LOCALISATION : laboutik/views.py

    Compare sous verrou par services_table.reprendre_la_vente_de_l_addition.

    Le total passe par `_calculer_total_panier_centimes`, jamais par un calcul
    « prix × quantité » écrit ici : la garde test_garde_aucun_amount_fois_qty.py
    refuse tout nouveau calcul de ce type dans le code.
    / The total goes through `_calculer_total_panier_centimes`: the guard test refuses
    any new "price × quantity" computation.

    :param articles_panier: liste de `_articles_du_panier_et_de_l_addition`
    :return: total en centimes (int)
    """
    articles_deja_commandes_sur_l_addition = []
    for article in articles_panier:
        if article.get("deja_commande", False):
            articles_deja_commandes_sur_l_addition.append(article)
    return _calculer_total_panier_centimes(articles_deja_commandes_sur_l_addition)


def _refus_si_l_addition_a_bouge_avant_le_debit(request, articles_panier):
    """
    Refuse un paiement d'addition de table AVANT un debit sur l'ancien Fedow, si
    l'addition a bouge depuis sa lecture.
    / Refuses a table bill payment BEFORE an old-Fedow debit if the bill moved.

    LOCALISATION : laboutik/views.py

    Le debit sur l'ancien Fedow est un appel reseau, hors de la transaction du
    paiement. Le controle sous verrou (reprendre_la_vente_de_l_addition) arrive
    apres : s'il echoue, la carte est deja debitee sans vente. Ce controle, sans
    verrou, evite ce cas quand un autre terminal a deja encaisse, partage ou
    modifie l'addition (services_table.l_addition_a_change_depuis_sa_lecture).
    / Old-Fedow debit is a network call outside the payment transaction; this
    unlocked check avoids a debit without sale in the usual case.

    Appelee par / Called by : _payer_par_nfc(), _executer_paiement_complementaire(),
    juste avant le premier debit sur l'ancien Fedow.

    :param request: POST de #addition-form
    :param articles_panier: liste de `_articles_du_panier_et_de_l_addition`
    :return: reponse d'erreur, ou None si le paiement peut continuer
    """
    # Les articles « deja commandes » viennent de l'addition lue au debut du
    # paiement. Sans eux, ce paiement ne porte pas sur une addition de table.
    # / "Already ordered" articles come from the bill read at the start.
    le_paiement_porte_sur_une_addition = False
    for article in articles_panier:
        if article.get("deja_commande", False):
            le_paiement_porte_sur_une_addition = True
    if not le_paiement_porte_sur_une_addition:
        return None

    table_de_l_addition, vente_de_l_addition = _addition_de_table_postee(request.POST)
    # Plus de vente en attente pour cette table : un autre terminal l'a encaissee.
    # / No pending sale left for this table: another terminal settled it.
    if vente_de_l_addition is None:
        return _reponse_table_deja_encaissee(request)

    total_de_l_addition_lu = _total_de_l_addition_lu(articles_panier)
    if l_addition_a_change_depuis_sa_lecture(
        table_de_l_addition, vente_de_l_addition, total_de_l_addition_lu
    ):
        return _reponse_addition_modifiee(request)
    return None


def _reponse_addition_modifiee(request):
    """
    Message du paiement refuse : l'addition a change sous le verrou de la table.
    / Message of a refused payment: the bill changed under the table lock.

    LOCALISATION : laboutik/views.py

    Appelee par / Called by : PaiementViewSet.payer(), payer_complementaire()
    """
    context_erreur = {
        "action": "window.location.reload();",
        "msg_type": "warning",
        "msg_content": _("L'addition a changé : encaissez le nouveau total."),
        "selector_bt_retour": "#messages",
    }
    return render(
        request, "laboutik/partial/hx_messages.html", context_erreur, status=400
    )


def _reponse_table_deja_encaissee(request):
    """
    Message de la caisse qui arrive apres un autre terminal, sur la meme table.
    / Message for the terminal that arrives after another one on the same table.

    LOCALISATION : laboutik/views.py

    Appelee par / Called by : PaiementViewSet.payer(), payer_complementaire()
    """
    context_erreur = {
        "action": "window.location.reload();",
        "msg_type": "warning",
        "msg_content": _("Cette table vient d'être encaissée."),
        "selector_bt_retour": "#messages",
    }
    return render(
        request, "laboutik/partial/hx_messages.html", context_erreur, status=400
    )


def _reponse_vente_incoherente(request, erreur_d_egalite):
    """
    Message du paiement refuse : les reglements ne couvrent pas les lignes de la vente.
    / Message of a refused payment: the payments do not cover the sale's lines.

    LOCALISATION : laboutik/views.py

    `encaisser_vente` (BaseBillet/services_vente.py) leve `EgaliteDeVenteRompue`
    DANS le bloc atomic du paiement : tout est deja annule quand on arrive ici
    (lignes, reglement, stock). On journalise et on affiche un message, jamais une 500.
    Les flux NFC attrapent cette exception eux-memes : ils ont un debit du reseau a
    journaliser en plus.
    / Raised inside the payment's atomic block: everything is already rolled back.
    We log it and show a message, never a 500.

    Appelee par / Called by : PaiementViewSet.payer(), payer_complementaire()

    :param request: la requete du paiement
    :param erreur_d_egalite: l'exception `EgaliteDeVenteRompue`
    :return: reponse 409 avec le message d'erreur
    """
    logger.error(f"Paiement refusé (égalité de vente rompue) : {erreur_d_egalite}")
    context_erreur = {
        "action": "initUrlAddition();",
        "msg_type": "warning",
        "msg_content": _(
            "Le paiement n'a pas été enregistré : la vente est incohérente. "
            "Prévenez un responsable du lieu."
        ),
        "selector_bt_retour": "#messages",
    }
    return render(
        request, "laboutik/partial/hx_messages.html", context_erreur, status=409
    )


def _url_de_la_grille_des_tables(uuid_pv, type_app):
    """
    L'adresse du point de vente sans id_table : la grille des tables.
    / The POS address without id_table: the table grid.
    """
    parametres_de_la_grille = urlencode(
        {
            "uuid_pv": uuid_pv,
            "type_app": type_app,
        }
    )
    return f"{reverse('laboutik-caisse-point_de_vente')}?{parametres_de_la_grille}"


def _bandeau_de_table_hors_bande(request, table, donnees_post):
    """
    Le bandeau de table a jour, pour un swap hors bande (hx-swap-oob).
    / The up-to-date table banner, for an out-of-band swap.

    LOCALISATION : laboutik/views.py

    Ajoute a la reponse de ajouter_a_la_table() et du paiement d'une table :
    le ticket montre tout de suite les lignes envoyees et le nouveau statut.

    :return: HTML (str) de partial/_addition_de_table.html, avec hx-swap-oob
    """
    context_du_bandeau = {
        "addition_de_table": resume_de_l_addition(table),
        "url_de_la_grille_des_tables": _url_de_la_grille_des_tables(
            donnees_post.get("uuid_pv", ""),
            donnees_post.get("type_app", "unknown"),
        ),
        "hors_bande": True,
    }
    return render(
        request, "laboutik/partial/_addition_de_table.html", context_du_bandeau
    ).content.decode()


def _cloturer_l_addition_payee(request, reponse_du_paiement, cle_du_paiement=None):
    """
    Apres un paiement : si l'addition de la table est reglee, on libere la table.
    / After a payment: if the table bill is settled, the table is freed.

    LOCALISATION : laboutik/views.py

    Appelee par payer() et payer_complementaire(), apres le paiement, SOUS LE MEME
    VERROU d'idempotence (_executer_avec_cle_idempotence) : un double envoi attend la
    fin de la premiere requete (paiement ET cloture), puis voit « deja enregistre ».
    / Called under the same idempotency lock as the payment.

    L'addition est reglee si la table, encore occupee, n'a plus de vente en attente :
    le paiement a encaisse sa vente (lignes en V). Un refus, un ecran « fonds
    insuffisants » ou une popup laissent la vente en attente, et la table telle quelle.
    Le panier en cours a ete ecrit dans la vente par le paiement lui-meme
    (views.py:_creer_lignes_articles) : rien a y rattacher ici.
    / Settled = the occupied table has no pending sale left.

    FLUX :
    1. `cloturer_l_addition` : table LIBRE.
    2. Le bandeau de table a jour est ajoute a la reponse (swap hors bande).

    :param request: la requete du paiement (POST de #addition-form)
    :param reponse_du_paiement: la reponse HTML du flux de paiement
    :param cle_du_paiement: la cle d'idempotence du paiement (non lue : gardee pour
        les appelants)
    :return: la meme reponse, avec le bandeau a jour si la table a ete payee
    """
    id_table = request.POST.get("id_table", "")
    if not id_table:
        return reponse_du_paiement
    try:
        table = Table.objects.get(uuid=id_table)
    except (Table.DoesNotExist, ValueError, DjangoValidationError):
        return reponse_du_paiement

    la_table_est_occupee = table.statut != Table.LIBRE
    l_addition_est_reglee = vente_de_l_addition_de_la_table(table) is None
    if not (la_table_est_occupee and l_addition_est_reglee):
        return reponse_du_paiement

    cloturer_l_addition(table)

    reponse_du_paiement.content = (
        reponse_du_paiement.content.decode()
        + _bandeau_de_table_hors_bande(request, table, request.POST)
    ).encode()
    return reponse_du_paiement


def _ouvrir_la_vente_de_caisse(
    request,
    point_de_vente,
    uuid_transaction,
    consigne_dans_panier,
    carte_client,
    adherent,
    articles_panier,
):
    """
    Ouvre la vente d'un encaissement à UN moyen de paiement (espèces, CB, chèque,
    OFFRIR). Appelée DANS le `transaction.atomic()` du paiement, avant les lignes.
    / Opens the sale of a one-method collection, inside the payment's atomic block.

    LOCALISATION : laboutik/views.py

    - nature : AVOIR pour un retour de consigne (le panier n'a alors que des retours :
      garde de `_executer_paiement`), VENTE sinon, recharges comprises (une recharge est
      un article hors chiffre d'affaires d'une vente ordinaire, D10) ;
    - clé d'idempotence : l'identifiant du paiement (`uuid_transaction`), le même que
      sur les lignes. Un rejeu de la même clé retrouve cette vente ;
    - client : l'adhérent identifié, sinon le titulaire de la carte du client ;
    - carte : la carte du client (recharges), si elle est connue.
    / AVOIR for a deposit return, VENTE otherwise; the payment id is the idempotency key.

    FLUX : _payer_par_carte_ou_cheque / _payer_en_especes → CETTE FONCTION →
    _creer_lignes_articles(vente=...) → _executer_recharges(vente=...) →
    _regler_et_encaisser_la_vente_de_caisse()

    :return: la `Vente` EN_ATTENTE
    """
    if consigne_dans_panier:
        nature_de_la_vente = Vente.Nature.AVOIR
    else:
        nature_de_la_vente = Vente.Nature.VENTE

    client_de_la_vente = None
    if adherent is not None:
        client_de_la_vente = adherent["user"]
    elif carte_client is not None:
        client_de_la_vente = carte_client.user

    # Table du mode restaurant avec une addition : on encaisse la vente de
    # l'addition, deja ouverte, au lieu d'en ouvrir une nouvelle.
    # / Restaurant table with a bill: settle the bill's sale instead of a new one.
    table_de_l_addition, vente_de_l_addition = _addition_de_table_postee(
        request.POST
    )
    if vente_de_l_addition is not None:
        return reprendre_la_vente_de_l_addition(
            table_de_l_addition,
            vente_de_l_addition,
            _total_de_l_addition_lu(articles_panier),
            idempotency_key=str(uuid_transaction),
            client=client_de_la_vente,
            carte=carte_client,
        )

    return ouvrir_vente(
        origine=SaleOrigin.LABOUTIK,
        nature=nature_de_la_vente,
        point_de_vente=point_de_vente,
        operateur=_operateur_de_la_caisse(request),
        client=client_de_la_vente,
        carte=carte_client,
        idempotency_key=str(uuid_transaction),
        table=table_de_l_addition,
    )


def _regler_et_encaisser_la_vente_de_caisse(
    vente, articles_panier, moyen_paiement_code
):
    """
    Écrit le ou les règlements d'un encaissement, puis encaisse la vente.
    Dernière étape du `transaction.atomic()` du paiement.
    / Writes the payment(s) of a collection, then settles the sale. Last step.

    LOCALISATION : laboutik/views.py

    - espèces, CB, chèque : UN règlement, du montant encaissé (la somme demandée au
      client, sans les recharges cadeau ; négatif pour un retour de consigne) ;
    - OFFRIR (code « gift ») : aucun règlement ici. Le service de vente a déjà écrit un
      règlement « offert » (FREE) par article offert à montant non nul ;
    - aucun règlement de 0 : une vente gratuite n'en a pas.
    Puis `encaisser_vente` vérifie les deux égalités de la vente et pose son numéro :
    si elles ne tiennent pas, il lève `EgaliteDeVenteRompue` et toute la transaction du
    paiement est annulée (lignes, recharges, adhésions).
    / Cash, card, cheque: one payment of the collected amount; GIFT: none here (the
    service wrote FREE). Then settle: a broken equality rolls back the whole payment.

    :param vente: la `Vente` EN_ATTENTE ouverte par `_ouvrir_la_vente_de_caisse`
    :param articles_panier: liste de dicts de _extraire_articles_du_panier()
    :param moyen_paiement_code: code d'interface ("espece", "carte_bancaire", "CH", "gift")
    :return: tuple (la `Vente` encaissée, produits dont le stock est devenu négatif)
    """
    moyen_en_base = MAPPING_CODES_PAIEMENT[moyen_paiement_code]
    paiement_offert_par_le_lieu = moyen_en_base == PaymentMethod.FREE

    if not paiement_offert_par_le_lieu:
        montant_encaisse_en_centimes = _somme_encaissee_du_panier_en_centimes(
            articles_panier
        )
        if montant_encaisse_en_centimes != 0:
            ajouter_reglement(
                vente,
                moyen=moyen_en_base,
                montant=montant_encaisse_en_centimes,
            )

    # Encaissement, puis les lignes passent en V et sortent leur stock.
    # / Settle, then the lines become VALID and take their stock out.
    return encaisser_et_valider(vente)


# -------------------------------------------------------------------------- #
#  ViderCarteSerializer — validation du POST /laboutik/paiement/vider_carte/  #
#  / ViderCarteSerializer — validation for POST /laboutik/paiement/vider_carte/ #
# -------------------------------------------------------------------------- #


class ViderCarteSerializer(serializers.Serializer):
    """
    Valide le POST de saisie d'un vider carte au POS.
    Validates the POST form for a POS card refund.
    """

    tag_id = serializers.CharField(max_length=8)
    uuid_pv = serializers.UUIDField()
    vider_carte = serializers.BooleanField(required=False, default=False)
    # Choix fait dans la popup retour carte (hx_card_feedback.html).
    # Vide quand on vient de la tuile « Vider carte ».
    # / Choice made in the card feedback popup. Blank from the POS tile.
    action_carte = serializers.ChoiceField(
        choices=["cloturer", "vider"],
        required=False,
        allow_blank=True,
        default="",
    )

    def validate_tag_id(self, value):
        return value.strip().upper()


# --------------------------------------------------------------------------- #
#  PaiementViewSet — HTMX partials du flux de paiement                        #
# --------------------------------------------------------------------------- #


class PaiementViewSet(viewsets.ViewSet):
    """
    Partials HTMX pour le flux de paiement de la caisse.
    HTMX partials for the cash register payment flow.

    Flux de paiement (3 étapes) / Payment flow (3 steps) :
    1. moyens_paiement() → affiche les boutons de paiement disponibles / shows available payment buttons
    2. confirmer()       → écran de confirmation + saisie espèce / confirmation screen + cash input
    3. payer()           → exécute le paiement (DB) + retour succès ou fonds insuffisants
                           executes payment (DB) + returns success or insufficient funds

    Annexes / Utilities :
    - lire_nfc()       → attente lecture carte NFC pour paiement cashless / NFC card read for cashless payment
    - verifier_carte() → attente lecture carte NFC pour vérification solde / NFC card read for balance check
    - retour_carte()   → affiche le solde de la carte scannée / shows the scanned card balance
    """

    # HasLaBoutikTerminalAccess : terminal appairé ou admin du lieu.
    # HasResponsableCaisseEnSession : un responsable a ouvert la caisse (laboutik/permissions.py).
    # / Paired terminal or venue admin, then: a manager opened the register.
    permission_classes = [HasLaBoutikTerminalAccess, HasResponsableCaisseEnSession]

    def handle_exception(self, exc):
        # Caisse pas encore ouverte : retour à l'écran d'ouverture (voir la fonction).
        # / Register not opened yet: back to the opening screen.
        reponse_caisse_fermee = _renvoyer_vers_l_ecran_d_ouverture_si_caisse_fermee(
            self, exc
        )
        if reponse_caisse_fermee is not None:
            return reponse_caisse_fermee
        return super().handle_exception(exc)

    # ----------------------------------------------------------------------- #
    #  Garde stock au clic : texte du refus                                    #
    #  Click stock guard: refusal message                                      #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["get"],
        url_path="stock_insuffisant",
        url_name="stock_insuffisant",
    )
    def stock_insuffisant(self, request):
        """
        GET /laboutik/paiement/stock_insuffisant/
        Rend la popup standard (hx_messages.html) qui explique un ajout refuse.
        / Renders the standard popup explaining a refused cart addition.

        LOCALISATION : laboutik/views.py

        FLUX :
        1. Clic sur une tuile (ou un tarif de la popup).
        2. articles.js:verifierStockAvantAjout() refuse l'ajout tout de suite
           (pas d'attente reseau pour bloquer).
        3. Elle appelle cette vue en htmx.ajax → cible #messages (outerHTML).
        4. On relit le stock EN BASE et on ecrit un message clair :
           deja dans le panier / en stock / encore possible.

        Si le stock en base permet finalement l'ajout (le badge de la tuile
        etait en retard), on le dit : le caissier retouche l'article.
        / If the DB stock actually allows it (stale tile badge), say so.

        Parametres GET (StockInsuffisantSerializer) :
        - product_uuid, quantite_au_panier, quantite_a_ajouter
        """
        from laboutik.serializers import StockInsuffisantSerializer

        serializer = StockInsuffisantSerializer(data=request.GET)
        if not serializer.is_valid():
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Stock insuffisant — vente refusée."),
                },
                status=400,
            )

        produit = get_object_or_404(
            Product, uuid=serializer.validated_data["product_uuid"]
        )
        stock = stock_suivi_du_produit_ou_none(produit)

        # Pas de stock gere, ou vente hors stock autorisee : l'ajout etait permis.
        # Le badge de la tuile etait en retard sur la base.
        # / No managed stock, or out-of-stock sale allowed: the tile badge was stale.
        if stock is None or stock.autoriser_vente_hors_stock:
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "info",
                    "msg_content": _(
                        "Le stock vient de changer. Touchez à nouveau l'article."
                    ),
                },
            )

        quantite_au_panier = serializer.validated_data["quantite_au_panier"]
        quantite_a_ajouter = serializer.validated_data["quantite_a_ajouter"]
        # Le disponible : le stock reel moins le stock reserve par les ventes en attente.
        # / Available: real stock minus stock reserved by pending sales.
        quantite_disponible = quantite_disponible_a_la_caisse(stock)
        encore_possible = max(quantite_disponible - quantite_au_panier, 0)

        if encore_possible >= quantite_a_ajouter:
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "info",
                    "msg_content": _(
                        "Le stock vient de changer. Touchez à nouveau l'article."
                    ),
                },
            )

        # Message en lignes courtes (FALC). Quantites lisibles : 2, 50 cl, 1.5 L, 800 g.
        # / Short lines. Readable quantities.
        lignes_du_message = [
            _("%(nom)s : stock insuffisant.") % {"nom": produit.name},
            _("Déjà dans le panier : %(quantite)s")
            % {"quantite": _formater_stock_lisible(quantite_au_panier, stock.unite)},
            _("En stock : %(quantite)s")
            % {"quantite": _formater_stock_lisible(quantite_disponible, stock.unite)},
        ]
        if encore_possible > 0:
            lignes_du_message.append(
                _("Vous pouvez encore en ajouter : %(quantite)s")
                % {"quantite": _formater_stock_lisible(encore_possible, stock.unite)}
            )
        else:
            lignes_du_message.append(_("Vous ne pouvez plus en ajouter."))

        return render(
            request,
            "laboutik/partial/hx_messages.html",
            {
                "msg_type": "warning",
                "msg_content": "\n".join(str(ligne) for ligne in lignes_du_message),
            },
        )

    # ----------------------------------------------------------------------- #
    #  Étape 1 : afficher les moyens de paiement disponibles                   #
    #  Step 1: show available payment methods                                  #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["post"],
        url_path="moyens_paiement",
        url_name="moyens_paiement",
    )
    def moyens_paiement(self, request):
        """
        POST /laboutik/paiement/moyens_paiement/
        Reçoit les articles sélectionnés (via le formulaire d'addition),
        calcule le total et retourne les boutons de paiement disponibles.
        Receives selected articles (from the addition form),
        calculates the total and returns available payment buttons.
        """
        # --- Charger le PV depuis la DB ---
        # --- Load PV from DB ---
        uuid_pv = request.POST.get("uuid_pv")
        try:
            point_de_vente = PointDeVente.objects.get(uuid=uuid_pv)
        except (PointDeVente.DoesNotExist, ValueError):
            context_erreur = {
                "msg_type": "warning",
                "msg_content": _("Point de vente introuvable"),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=404
            )

        # --- Vérifier que le responsable de la caisse a accès au PV ---
        # --- Check that the register's manager has access to the PV ---
        _valider_acces_au_point_de_vente(request, uuid_pv)

        state = _construire_state(point_de_vente, user=request.user)

        # --- Extraire les articles du panier depuis le POST ---
        # --- Extract cart articles from POST ---
        # Avec une table : le panier + l'addition de la table.
        # / With a table: the cart + the table bill.
        try:
            articles_panier = _articles_du_panier_et_de_l_addition(
                request.POST,
                point_de_vente,
                recharge_permise=_le_responsable_peut_recharger(request),
            )
        except ValueError as e:
            context_erreur = {
                "msg_type": "warning",
                "msg_content": str(e),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # --- Une seule monnaie par panier : refus des le clic sur VALIDER ---
        # La garde reelle est dans _executer_paiement ; ici, le caissier est
        # prevenu avant de choisir un moyen de paiement.
        # / One currency per cart: the cashier is told as soon as they validate.
        try:
            _monnaie_du_panier(articles_panier)
        except ValueError as erreur_de_monnaie:
            context_erreur = {
                "msg_type": "warning",
                "msg_content": str(erreur_de_monnaie),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # --- Une table n'est encaissee qu'une fois ses articles envoyes ---
        # / A table is paid only once its articles were sent
        refus_des_articles_a_envoyer = _refus_si_des_articles_restent_a_envoyer(
            request, articles_panier, point_de_vente
        )
        if refus_des_articles_a_envoyer is not None:
            return refus_des_articles_a_envoyer

        # --- Vérifier le stock AVANT de proposer les moyens de paiement ---
        # Sans ce contrôle, le caissier choisissait espèces ou CB,
        # et l'erreur "stock insuffisant" n'arrivait qu'au moment de payer.
        # Le contrôle reste aussi dans payer() : un autre poste a pu vendre
        # le dernier article entre les deux clics.
        # Les recharges ne sont pas concernées (même filtre que dans payer()).
        # / Check stock BEFORE showing payment methods, so the error shows on VALIDER
        # instead of after the payment method choice. payer() keeps its own check.
        articles_hors_recharges = []
        for article_du_panier in articles_panier:
            if article_du_panier["product"].methode_caisse not in METHODES_RECHARGE:
                articles_hors_recharges.append(article_du_panier)
        erreurs_stock = _valider_stock_panier(articles_hors_recharges)
        if erreurs_stock:
            context_erreur = {
                "msg_type": "warning",
                "msg_content": _formater_erreurs_stock(erreurs_stock),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # --- Calculer le total en centimes puis convertir en euros ---
        # --- Calculate total in centimes then convert to euros ---
        total_centimes = _calculer_total_panier_centimes(articles_panier)
        total_en_euros = total_centimes / 100

        # --- Déterminer les moyens de paiement disponibles ---
        # --- Determine available payment methods ---
        # Si le panier contient des recharges (RE/RC/TM), NFC est exclu
        # If the cart contains top-ups (RE/RC/TM), NFC is excluded
        moyens_paiement_disponibles = _determiner_moyens_paiement(
            point_de_vente, articles_panier
        )
        # Addition de table : especes, CB ou cheque seulement
        # / Table bill: cash, card or cheque only
        moyens_paiement_disponibles = _moyens_d_une_addition_de_table(
            moyens_paiement_disponibles, request.POST
        )

        # Si le panier contient des recharges, le template doit demander un scan NFC client
        # If the cart contains top-ups, the template must request a client NFC scan
        panier_a_recharges = _panier_contient_recharges(articles_panier)

        # Si le panier contient des adhésions, le template doit demander l'identification client
        # (scan NFC ou formulaire email/nom/prénom)
        # If the cart contains memberships, the template must request client identification
        # (NFC scan or email/name form)
        panier_a_adhesions = any(
            a["product"].categorie_article == Product.ADHESION for a in articles_panier
        )

        # Si le panier contient des billets, on demande aussi l'identification
        # (pour Reservation.user_commande). L'email est optionnel (to_mail).
        # / If the cart contains tickets, we also request identification
        # (for Reservation.user_commande). Email is optional (to_mail).
        panier_a_billets = False
        for article_panier in articles_panier:
            if article_panier.get("est_billet", False):
                panier_a_billets = True
                break

        # Le panier necessite un client si il contient des recharges, adhesions ou billets.
        # Dans ce cas, on demande une identification AVANT le choix du moyen de paiement.
        # / Cart requires a client if it contains top-ups, memberships or tickets.
        # In that case, we ask for identification BEFORE payment method choice.
        panier_necessite_client = (
            panier_a_recharges or panier_a_adhesions or panier_a_billets
        )

        # Liste des moyens de paiement en CSV pour propagation via templates HTMX
        # / Payment methods as CSV for propagation through HTMX templates
        moyens_paiement_csv = ",".join(moyens_paiement_disponibles)

        # Tuile OFFRIR : responsable en mode gerant et panier offrable.
        # / GIFT tile: manager-mode register manager and giftable cart.
        # Une addition de table s'offre aussi (MOYENS_D_UNE_ADDITION_DE_TABLE).
        # / A table bill can be gifted too.
        est_mode_gerant = _panier_peut_etre_offert(
            articles_panier, request
        ) and "gift" in _moyens_d_une_addition_de_table(["gift"], request.POST)

        # Tuile PARTAGER : le panier peut etre partage (_raison_du_refus_du_partage).
        # Avec une table, le panier en cours doit d'abord etre ajoute a la table :
        # on partage l'addition, pas un panier a moitie commande.
        # / SHARE tile: the cart can be shared. With a table, the current cart must
        #   be added to the table first.
        table_de_l_addition, _vente_de_l_addition = _addition_de_table_postee(
            request.POST
        )
        panier_en_cours_sur_une_table = table_de_l_addition is not None and (
            _panier_du_formulaire_a_des_articles(request.POST)
        )
        partage_possible = (
            not panier_en_cours_sur_une_table
            and _raison_du_refus_du_partage(articles_panier, moyens_paiement_disponibles)
            is None
        )

        # Le flux de remboursement ne s'affiche que si le panier est ENTIEREMENT
        # composé de retours. Sur un panier mélangé, le total passé en valeur absolue
        # annoncerait « à rembourser » un montant que le client doit : le caissier
        # lirait l'inverse de la vérité. Le POST d'un tel panier est refusé par
        # `payer()`, mais cet écran vient avant.
        # / The refund screen only shows on a cart made ONLY of returns: on a mixed cart
        #   the absolute total would announce a refund for money the customer owes.
        consigne_dans_panier = _panier_est_uniquement_retour_consigne(articles_panier)
        if consigne_dans_panier:
            total_en_euros = abs(total_en_euros)

        # Moyen choisi d'avance par une touche du clavier du mode restaurant
        # (partial/win_bottom_right.html). La tuile de ce moyen se declenche
        # seule a l'affichage (_tuiles_paiement.html). Si ce moyen n'est pas
        # propose pour ce panier, sa tuile n'existe pas : la liste complete
        # s'affiche, comme apres VALIDER. Seuls les codes connus passent.
        # / Method picked ahead by a restaurant keypad key. Its tile fires on
        # display; if that method is not offered, the full list shows.
        moyens_preferes_connus = ["espece", "carte_bancaire", "CH", "nfc", "gift", "mix"]
        moyen_prefere = request.POST.get("moyen_prefere", "")
        if moyen_prefere not in moyens_preferes_connus:
            moyen_prefere = ""

        context = {
            "state": state,
            "moyens_paiement": moyens_paiement_disponibles,
            "moyens_paiement_csv": moyens_paiement_csv,
            # Total en euros, ou dans la monnaie d'un panier en points
            # / Total in euros, or in a points cart's currency
            "currency_data": _currency_data_du_panier(articles_panier),
            "total": total_en_euros,
            "mode_gerant": est_mode_gerant,
            "partage_possible": partage_possible,
            "deposit_is_present": consigne_dans_panier,
            "comportement": point_de_vente.comportement,
            "panier_a_recharges": panier_a_recharges,
            "panier_a_adhesions": panier_a_adhesions,
            "panier_a_billets": panier_a_billets,
            "panier_necessite_client": panier_necessite_client,
            "moyen_prefere": moyen_prefere,
            # Panier a 0 € : un seul bouton VALIDER (_tuiles_paiement.html).
            # / Free cart: a single VALIDER button.
            "panier_est_gratuit": total_centimes == 0 and len(articles_panier) > 0,
            # Total annonce d'une addition : payer() le compare au sien.
            # / Announced bill total: payer() compares it with its own.
            "total_attendu_addition": _total_attendu_de_l_addition(
                request.POST, articles_panier
            ),
            # Nouvelle cle a chaque affichage des moyens de paiement : un double
            # envoi de payer() arrive avec la meme cle (_executer_avec_cle_idempotence).
            # / New key each time payment methods are shown.
            "cle_idempotence_paiement": uuid_module.uuid4(),
        }
        return render(request, "laboutik/partial/hx_display_type_payment.html", context)

    # ----------------------------------------------------------------------- #
    #  Étape 2 : écran de confirmation avant paiement                          #
    #  Step 2: confirmation screen before payment                              #
    # ----------------------------------------------------------------------- #

    @action(detail=False, methods=["get"], url_path="confirmer", url_name="confirmer")
    def confirmer(self, request):
        """
        GET /laboutik/paiement/confirmer/
        Affiche l'écran de confirmation avec le moyen de paiement choisi.
        Pour les espèces, un champ de saisie permet d'entrer la somme donnée.
        Displays the confirmation screen with the chosen payment method.
        For cash, an input field allows entering the amount given.
        """
        moyen_paiement_choisi = request.GET.get("method")
        uuid_transaction = request.GET.get("uuid_transaction", "")

        # Convertir le total en float — le parametre GET peut contenir une virgule
        # (locale francaise : USE_L10N rend "5,0" au lieu de "5.0" dans le template).
        # / Convert total to float — GET param may contain comma (French locale).
        total_brut = request.GET.get("total", "0")
        total_brut = total_brut.replace(",", ".")
        try:
            total_a_payer = float(total_brut)
        except (ValueError, TypeError):
            total_a_payer = 0

        # complement=1 : on vient de la popup « Complément de paiement »
        # (hx_complement_paiement.html). Valider soumettra #complement-form
        # vers payer_complementaire, et pas #addition-form vers payer.
        # / complement=1: coming from the NFC complement popup. Validate will
        # submit #complement-form to payer_complementaire instead of payer.
        est_complement = request.GET.get("complement") == "1"

        # recharge=1 : on vient de l'ecran « Recharger » du check carte
        # (hx_card_recharge.html). Valider soumettra #card-recharge-form
        # vers payer, et pas #addition-form.
        # / recharge=1: coming from the check-card top-up screen. Validate will
        # submit #card-recharge-form to payer instead of #addition-form.
        est_recharge = request.GET.get("recharge") == "1"

        context = {
            "method": moyen_paiement_choisi,
            "total": total_a_payer,
            "payment_translation": PAYMENT_METHOD_TRANSLATIONS.get(
                moyen_paiement_choisi, ""
            ),
            "uuid_transaction": uuid_transaction,
            "currency_data": CURRENCY_DATA,
            "est_complement": est_complement,
            "est_recharge": est_recharge,
        }
        return render(request, "laboutik/partial/hx_confirm_payment.html", context)

    # ----------------------------------------------------------------------- #
    #  Étape 3 : exécuter le paiement                                          #
    #  Step 3: execute the payment                                             #
    # ----------------------------------------------------------------------- #

    @action(detail=False, methods=["post"], url_path="payer", url_name="payer")
    def payer(self, request):
        """
        POST /laboutik/paiement/payer/
        Protege le paiement contre un double envoi, puis l'execute.
        / Guards the payment against a double submit, then runs it.

        LOCALISATION : laboutik/views.py

        Le serveur a pose une cle d'idempotence dans le formulaire au moment
        d'afficher les moyens de paiement (moyens_paiement, champ
        cle_idempotence_paiement). Un double appui sur « Valider », ou un
        renvoi apres une coupure reseau, arrive donc avec la MEME cle.
        Voir _executer_avec_cle_idempotence().
        / The server put an idempotency key in the form when showing the payment
        methods. A double tap or a network retry arrives with the SAME key.

        Sans cle (ancien client) : le paiement s'execute comme avant.
        / Without a key (old client): the payment runs as before.
        """
        # Paiement PUIS cloture de l'addition, sous le meme verrou d'idempotence.
        # / Payment THEN bill closure, under the same idempotency lock.
        def payer_puis_cloturer_l_addition(request, uuid_transaction_impose=None):
            reponse_du_paiement = self._executer_paiement(
                request, uuid_transaction_impose=uuid_transaction_impose
            )
            return _cloturer_l_addition_payee(
                request, reponse_du_paiement, cle_du_paiement=uuid_transaction_impose
            )

        try:
            return _executer_avec_cle_idempotence(
                request,
                payer_puis_cloturer_l_addition,
            )
        except AdditionDejaReglee:
            return _reponse_table_deja_encaissee(request)
        except AdditionModifiee:
            return _reponse_addition_modifiee(request)
        except EgaliteDeVenteRompue as erreur_d_egalite:
            # Especes, CB, cheque : l'exception sort du bloc atomic du paiement.
            # / Cash, card, cheque: the exception leaves the payment's atomic block.
            return _reponse_vente_incoherente(request, erreur_d_egalite)

    def _executer_paiement(self, request, uuid_transaction_impose=None):
        """
        Exécute le paiement et crée les LigneArticle en base.
        Executes the payment and creates LigneArticle records in DB.

        Le formulaire d'addition (côté client) envoie :
        The addition form (client-side) sends:
        - moyen_paiement : code du moyen ("espece", "carte_bancaire", "CH", "nfc")
        - total : montant en centimes / amount in cents
        - given_sum : somme donnée en centimes (espèces uniquement) / given sum in cents (cash only)
        - tag_id : tag NFC du client (cashless uniquement) / client NFC tag (cashless only)
        - uuid_pv : UUID du point de vente / point of sale UUID
        - uuid_transaction : UUID transaction précédente (complément fonds insuffisants)
                             previous transaction UUID (insufficient funds top-up)
        - repid-<uuid> : quantité de chaque article / quantity of each article
        """
        # --- Charger le PV depuis la DB ---
        # --- Load PV from DB ---
        donnees_paiement = request.POST.dict()
        uuid_pv = donnees_paiement.get("uuid_pv")
        try:
            point_de_vente = PointDeVente.objects.get(uuid=uuid_pv)
        except (PointDeVente.DoesNotExist, ValueError):
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _("Point de vente introuvable"),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=404
            )

        # --- Vérifier que le responsable de la caisse a accès au PV ---
        # --- Check that the register's manager has access to the PV ---
        _valider_acces_au_point_de_vente(request, uuid_pv)

        state = _construire_state(point_de_vente, user=request.user)

        # --- Normaliser les montants (les champs texte du formulaire → entiers) ---
        # --- Normalize amounts (form text fields → integers) ---
        # Le champ « total » du formulaire n'est jamais lu tel quel : il est
        # remplace plus bas par le total calcule depuis les articles. Il peut etre
        # vide (table payee avec un panier vide) : ne pas le convertir ici.
        # / The posted "total" is never trusted: replaced below by the server total.
        somme_donnee_brute = donnees_paiement.get("given_sum", "")
        if somme_donnee_brute == "":
            donnees_paiement["given_sum"] = 0
        else:
            # Le JS envoie « somme en euros x 100 ». Ce calcul peut donner
            # un nombre a virgule (ex : 329.99999999999994). int() planterait :
            # on arrondit d'abord, comme dans payer_complementaire.
            # / The JS sends "euros x 100", which can be a float: round first.
            try:
                donnees_paiement["given_sum"] = int(round(float(somme_donnee_brute)))
            except (ValueError, TypeError):
                donnees_paiement["given_sum"] = 0
        donnees_paiement["missing"] = 0

        # --- Extraire les articles du panier depuis la DB ---
        # --- Extract cart articles from DB ---
        # Avec une table : le panier + l'addition de la table.
        # / With a table: the cart + the table bill.
        try:
            articles_panier = _articles_du_panier_et_de_l_addition(
                request.POST,
                point_de_vente,
                recharge_permise=_le_responsable_peut_recharger(request),
            )
        except ValueError as e:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": str(e),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # --- Un panier vide ne se paie pas ---
        # Le bouton VALIDER est desactive quand le panier est vide (addition.js).
        # Ce n'est qu'un confort d'affichage : un POST force, ou un panier vide
        # pendant la lecture de la carte NFC, arrive quand meme ici.
        # Aucun flux de paiement ne sait traiter un panier vide : on refuse
        # avant tout routage et toute ecriture.
        # / An empty cart is never paid: refused before any routing or write.
        if not articles_panier:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _("Panier vide."),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # --- Table : tout est envoye, et le total est celui annonce ---
        # / Table: everything was sent, and the total is the announced one
        refus_des_articles_a_envoyer = _refus_si_des_articles_restent_a_envoyer(
            request, articles_panier, point_de_vente
        )
        if refus_des_articles_a_envoyer is not None:
            return refus_des_articles_a_envoyer
        refus_de_l_addition_changee = _refus_si_l_addition_a_change(
            request, articles_panier
        )
        if refus_de_l_addition_changee is not None:
            return refus_de_l_addition_changee

        # --- Une recharge cadeau se fait à part ---
        # La caisse additionne tous les articles pour la somme à payer : mêlée à
        # d'autres articles, la recharge cadeau serait payée par le client. Refus AVANT
        # l'aiguillage, donc avant toute écriture et tout débit de carte. Seule, elle
        # est créditée sans paiement (`identifier_client`).
        # / A gift top-up is done on its own: mixed carts refused before any write.
        if _panier_melange_recharge_cadeau_et_autres_articles(articles_panier):
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _(
                    "La recharge cadeau se fait à part : retirez les autres articles."
                ),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # --- Calculer le total en centimes ---
        # --- Calculate total in centimes ---
        consigne_dans_panier = _panier_contient_retour_consigne(articles_panier)
        total_centimes = _calculer_total_panier_centimes(articles_panier)
        total_en_euros = total_centimes / 100
        if consigne_dans_panier:
            total_en_euros = abs(total_en_euros)
            total_centimes = abs(total_centimes)
        donnees_paiement["total"] = total_centimes

        # Le total affiche a l'ecran de succes (payment.total) est celui du SERVEUR.
        # Le champ « total » du formulaire est calcule par le JS a partir des lignes
        # affichees : il ignore les recharges ajoutees par la zone de l'ecran
        # « client identifie » (champs caches sans ligne d'affichage).
        # / The success screen total is the SERVER total; the form's "total" field
        #   ignores the top-ups added from the identified-client zone.
        donnees_paiement["total"] = total_centimes

        moyen_paiement_code = donnees_paiement.get("moyen_paiement", "")

        # --- Addition de table : especes, CB ou cheque seulement ---
        # / Table bill: cash, card or cheque only
        refus_du_moyen = _refus_si_moyen_interdit_pour_une_table(
            request, moyen_paiement_code, panier_gratuit=total_centimes == 0
        )
        if refus_du_moyen is not None:
            return refus_du_moyen

        # --- Les deux gardes de la monnaie du panier ---
        # Elles tombent AVANT l'aiguillage, donc avant toute écriture en base.
        # `payer()` ne confronte jamais le moyen reçu à la liste proposée : sans
        # ces gardes, un POST forgé « espece » passerait par _creer_lignes_articles(),
        # qui ne lit pas la monnaie du tarif et ne débite aucune carte. La vente de
        # 300 points serait enregistrée comme 300 € en espèces.
        # / The two cart-currency guards, before any routing and any DB write.
        #   A forged cash POST would otherwise record 300 points as 300 € cash.
        # 1. Une seule monnaie par panier. / One currency per cart.
        try:
            monnaie_du_panier = _monnaie_du_panier(articles_panier)
        except ValueError as erreur_de_monnaie:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": str(erreur_de_monnaie),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # 2. Un panier en points ou en temps se paie uniquement par carte NFC.
        # / A points or time cart is paid only by NFC card.
        panier_en_points = monnaie_du_panier is not None
        if panier_en_points and moyen_paiement_code != "nfc":
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _(
                    "Un panier en points ou en temps se paie uniquement avec la "
                    "carte du client."
                ),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # --- Les deux gardes du retour de consigne ---
        # Elles tombent AVANT l'aiguillage, donc avant toute écriture en base.
        # / The two deposit-return guards, before any routing and any DB write.

        if consigne_dans_panier:
            # 1. Le panier mélangé est refusé.
            # Le total ci-dessus vient d'être passé en valeur absolue. Sur un panier
            # mixte (une bière à 3 € et un retour à -1 €), il vaut 2 € et l'écran
            # annoncerait « à rembourser 2 € » alors que le client DOIT 2 €. Un retour
            # de consigne est une opération isolée, comme au comptoir.
            # / Mixed carts refused: abs() above only makes sense on a wholly negative
            #   cart, otherwise the screen tells the cashier the opposite of the truth.
            if not _panier_est_uniquement_retour_consigne(articles_panier):
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _(
                        "Un retour de consigne se règle seul, sans autre article "
                        "dans le panier."
                    ),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request,
                    "laboutik/partial/hx_messages.html",
                    context_erreur,
                    status=400,
                )

            # 2. On ne rembourse qu'en espèces ou sur la carte du client.
            # Le filtrage des boutons est un confort d'affichage : `payer()` ne
            # confronte jamais le moyen reçu à la liste proposée, donc un POST forgé
            # passerait outre sans cette garde.
            # / Cash or the customer's card only. Button filtering is cosmetic: payer()
            #   never checks the posted method against the offered list.
            if moyen_paiement_code in ("carte_bancaire", "CH"):
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _(
                        "Un retour de consigne se rembourse en espèces ou sur la "
                        "carte du client."
                    ),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request,
                    "laboutik/partial/hx_messages.html",
                    context_erreur,
                    status=400,
                )

            # 3. Sur la carte du client, rendre de l'argent est une RECHARGE.
            # La cascade de débit de `_payer_par_nfc` cherche de quoi prélever : sur un
            # montant négatif elle s'arrête sans rien écrire, tout en affichant un
            # succès. Le remboursement a donc son propre flux.
            # / On the customer's card, giving money back is a TOP-UP. The debit cascade
            #   would stop without writing anything on a negative amount.
            if moyen_paiement_code == "nfc":
                return self._rembourser_consigne_par_nfc(
                    request,
                    state,
                    donnees_paiement,
                    articles_panier,
                    total_en_euros,
                    point_de_vente,
                    uuid_transaction_impose=uuid_transaction_impose,
                )

        # --- Transaction précédente (complément après fonds insuffisants) ---
        # --- Previous transaction (top-up after insufficient funds) ---
        # Phase 3 : sera implémenté avec fedow_core
        # Phase 3: will be implemented with fedow_core
        transaction_precedente = None

        # --- Aiguillage vers le bon flux de paiement ---
        # --- Route to the correct payment flow ---
        # `moyen_paiement_code` a été lu plus haut, avec les gardes du retour de consigne.
        # / Already read above, alongside the deposit-return guards.
        logger.info(
            f"payer: moyen={moyen_paiement_code}, total={total_centimes}cts, articles={len(articles_panier)}"
        )

        if moyen_paiement_code in ("carte_bancaire", "CH"):
            return self._payer_par_carte_ou_cheque(
                request,
                state,
                donnees_paiement,
                articles_panier,
                total_en_euros,
                total_centimes,
                consigne_dans_panier,
                transaction_precedente,
                moyen_paiement_code,
                uuid_transaction_impose=uuid_transaction_impose,
            )

        if moyen_paiement_code == "espece":
            return self._payer_en_especes(
                request,
                state,
                donnees_paiement,
                articles_panier,
                total_en_euros,
                total_centimes,
                consigne_dans_panier,
                transaction_precedente,
                moyen_paiement_code,
                uuid_transaction_impose=uuid_transaction_impose,
            )

        if moyen_paiement_code == "nfc":
            return self._payer_par_nfc(
                request,
                state,
                donnees_paiement,
                articles_panier,
                total_en_euros,
                total_centimes,
                consigne_dans_panier,
                moyen_paiement_code,
                point_de_vente,
                uuid_transaction_impose=uuid_transaction_impose,
            )

        # --- Panier offert : gratuit (billet a 0 €) ou OFFRIR du gerant ---
        # Le bouton « Valider » d'un panier gratuit et la tuile OFFRIR envoient
        # moyen_paiement=gift : la vente est enregistree « Offert » (FREE).
        # Le serveur decide seul : le total recalcule vaut 0, ou le responsable
        # est en mode gerant (lu en base) et le panier est offrable. Sans cette
        # garde, un POST force offrirait n'importe quel panier.
        # / Gifted cart: free (0 € ticket) or the manager's GIFT. The server alone
        #   decides: recomputed total is 0, or manager mode (from the database).
        if moyen_paiement_code == "gift":
            panier_est_gratuit = total_centimes == 0 and len(articles_panier) > 0
            panier_offert_par_le_gerant = _panier_peut_etre_offert(
                articles_panier, request
            )
            if not panier_est_gratuit and not panier_offert_par_le_gerant:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _("Ce panier n'est pas gratuit."),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request,
                    "laboutik/partial/hx_messages.html",
                    context_erreur,
                    status=400,
                )

            # Meme traitement qu'une CB : lignes de vente, billets, adhesions.
            # Le code "gift" donne PaymentMethod.FREE (MAPPING_CODES_PAIEMENT).
            # / Same processing as a card payment; "gift" maps to PaymentMethod.FREE.
            return self._payer_par_carte_ou_cheque(
                request,
                state,
                donnees_paiement,
                articles_panier,
                total_en_euros,
                total_centimes,
                consigne_dans_panier,
                transaction_precedente,
                moyen_paiement_code,
                uuid_transaction_impose=uuid_transaction_impose,
            )

        # Moyen de paiement non reconnu → erreur
        # Unrecognized payment method → error
        context_erreur = {
            "action": "initUrlAddition();",
            "msg_type": "warning",
            "msg_content": _("Il y a une erreur !"),
            "selector_bt_retour": "#messages",
        }
        return render(
            request, "laboutik/partial/hx_messages.html", context_erreur, status=400
        )

    # ------------------------------------------------------------------ #
    #  Flux de paiement : carte bancaire ou chèque                        #
    #  Payment flow: credit card or check                                 #
    # ------------------------------------------------------------------ #

    def _payer_par_carte_ou_cheque(
        self,
        request,
        state,
        donnees_paiement,
        articles_panier,
        total_en_euros,
        total_centimes,
        consigne_dans_panier,
        transaction_precedente,
        moyen_paiement_code,
        uuid_transaction_impose=None,
    ):
        """
        Paiement par carte bancaire ("carte_bancaire") ou chèque ("CH").
        Credit card or check payment.

        LOCALISATION : laboutik/views.py

        Pas de vérification côté serveur (le TPE ou le chèque est géré en dehors).
        On crée les LigneArticle en base puis on affiche le succès.
        Si le panier contient des recharges (RE/RC/TM), on crédite le wallet client.
        No server-side verification (the card terminal or check is handled externally).
        We create LigneArticle records in DB then display success.
        If the cart contains top-ups (RE/RC/TM), we credit the client wallet.

        """
        ip_client = request.META.get("REMOTE_ADDR", "0.0.0.0")

        # Recuperer le PV depuis les donnees de paiement (pour l'impression)
        # / Get the POS from payment data (for printing)
        uuid_pv = donnees_paiement.get("uuid_pv", "")
        point_de_vente = PointDeVente.objects.get(
            uuid=uuid_pv
        )

        # Identifiant unique de ce paiement — regroupe toutes les LigneArticle.
        # Si payer() a recu une cle d'idempotence, on la reutilise :
        # c'est elle qui permet de detecter un double envoi.
        # / Unique ID for this payment — groups all LigneArticle records.
        # Reuses the idempotency key from payer() when there is one.
        uuid_transaction = uuid_transaction_impose or uuid_module.uuid4()

        # Séparer articles normaux et recharges
        # Separate normal articles and top-ups
        articles_normaux = [
            a
            for a in articles_panier
            if a["product"].methode_caisse not in METHODES_RECHARGE
        ]
        articles_recharge = [
            a
            for a in articles_panier
            if a["product"].methode_caisse in METHODES_RECHARGE
        ]
        reservations_billets = []

        # Validation amont du stock pour les articles normaux.
        # Si un article a autoriser_vente_hors_stock=False et que le stock est
        # insuffisant, on bloque la vente AVANT d'ouvrir transaction.atomic().
        # / Upstream stock validation for normal articles.
        # If an article has autoriser_vente_hors_stock=False and stock is insufficient,
        # block the sale BEFORE opening transaction.atomic().
        erreurs_stock = _valider_stock_panier(articles_normaux)
        if erreurs_stock:
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _formater_erreurs_stock(erreurs_stock),
                },
                status=400,
            )

        # Resolution du wallet client AVANT le bloc atomic : _obtenir_ou_creer_wallet
        # peut faire un appel reseau Fedow (latence). Le faire DANS l'atomic
        # tiendrait un verrou DB pendant toute la latence reseau.
        # / Resolve the client wallet BEFORE the atomic block: _obtenir_ou_creer_wallet
        # may do a Fedow network call (latency). Doing it INSIDE the atomic would
        # hold a DB lock for the whole network latency.
        carte_client = None
        wallet_client = None
        if articles_recharge:
            tag_id_client = request.POST.get("tag_id", "").upper().strip()
            if not tag_id_client:
                raise ValueError(_("Tag NFC client requis pour les recharges"))

            # Une carte inconnue en local est demandée à l'ancien Fedow (hors atomic).
            # / A card unknown locally is fetched from the old Fedow (outside atomic).
            try:
                carte_client = trouver_ou_rapatrier_la_carte(tag_id_client)
            except CarteCashless.DoesNotExist:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _("Carte inconnue"),
                    "selector_bt_retour": "#messages",
                }
                return render(request, "laboutik/partial/hx_messages.html", context_erreur)
            except (FedowInjoignable, CarteDUnLieuNonMigre) as refus_de_la_carte:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": refus_de_la_carte.message_pour_l_ecran,
                    "selector_bt_retour": "#messages",
                }
                return render(request, "laboutik/partial/hx_messages.html", context_erreur)
            wallet_client = _obtenir_ou_creer_wallet(carte_client)

        # Resolution du membre d'une adhesion AVANT le bloc atomic, pour la meme raison de
        # latence — et une de plus, qui pese lourd : cette resolution DECLARE le membre a
        # Fedow. Faite dans l'atomic, un rollback ferait disparaitre le user local pendant
        # que Fedow garde deja sa cle RSA ; au retry Fedow refuserait la nouvelle cle, et
        # cet email deviendrait indeclarable a vie.
        # / Resolve the membership's member BEFORE the atomic, for the same latency reason
        #   plus a heavier one: it DECLARES the member to Fedow. A rollback would drop the
        #   local user while Fedow keeps their RSA key, making that email undeclarable.
        try:
            adherent = _resoudre_adherent_hors_atomic(request, articles_normaux)
        except ValueError as erreur_adherent:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": f"{erreur_adherent}",
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        produits_stock_negatif = []
        with db_transaction.atomic():
            # La vente du panier : ouverte en premier, encaissée en dernier, dans la
            # MEME transaction que les lignes. Si l'encaissement échoue, rien n'est
            # écrit. Sa clé d'idempotence est l'identifiant du paiement : un rejeu la
            # retrouve (_executer_avec_cle_idempotence).
            # / The cart's sale: opened first, settled last, in the SAME transaction.
            # Panier vide (tous les articles ont été écartés à la lecture) : rien n'est
            # vendu, aucune vente n'est ouverte, et la caisse répond par un succès sans
            # rien écrire. Le service refuse une vente sans article.
            # / Empty cart: nothing is sold, no sale is opened, a success writing nothing.
            vente = None
            panier_vide = len(articles_panier) == 0
            if not panier_vide:
                vente = _ouvrir_la_vente_de_caisse(
                    request,
                    point_de_vente,
                    uuid_transaction,
                    consigne_dans_panier,
                    carte_client,
                    adherent,
                    articles_panier,
                )

            # Articles normaux (ventes, adhesions) → LigneArticle
            # Normal articles (sales, memberships) → LigneArticle
            lignes_normales = []
            if articles_normaux:
                # Le stock sort à l'encaissement : la liste des stocks négatifs vient
                # de `_regler_et_encaisser_la_vente_de_caisse`, plus bas.
                # / Stock goes out at settlement: the negative-stock list comes later.
                lignes_normales, _stock_negatif_a_l_ecriture = _creer_lignes_articles(
                    articles_normaux,
                    moyen_paiement_code,
                    uuid_transaction=uuid_transaction,
                    point_de_vente=point_de_vente,
                    vente=vente,
                )

            # Recharges AVANT les adhesions, et l'ordre compte.
            # `wallet_client` a ete resolu plus haut : pour une carte anonyme, c'est son
            # wallet ephemere. Or la fusion d'adhesion DETACHE ce wallet de la carte. Recharger
            # apres creditrait donc un wallet que plus rien ne reference — argent inaccessible.
            # En rechargeant d'abord, la fusion ramasse le solde tout juste credite.
            # / Top-ups BEFORE memberships, and the order matters: the membership merge
            #   DETACHES the ephemeral wallet, so topping up after would credit a wallet
            #   nothing references any more. Top up first, the merge then collects it.
            if articles_recharge:
                _executer_recharges(
                    articles_recharge,
                    wallet_client,
                    carte_client,
                    code_methode_paiement=moyen_paiement_code,
                    ip_client=ip_client,
                    point_de_vente=point_de_vente,
                    vente=vente,
                    uuid_transaction=uuid_transaction,
                )

            # Adhesions → creer les Memberships et les rattacher aux LigneArticle
            # Memberships → create Membership records and link them to LigneArticle
            _creer_adhesions_depuis_panier(
                request,
                articles_normaux,
                lignes_articles=lignes_normales,
                adherent=adherent,
            )

            # Billets → creer Reservation + Tickets et rattacher aux LigneArticle
            # Tickets → create Reservation + Tickets and link them to LigneArticle
            reservations_billets = _creer_billets_depuis_panier(
                request,
                articles_normaux,
                lignes_articles=lignes_normales,
            )

            # En DERNIER : les liens adhésion / billet sont posés sur les lignes, la
            # vente peut être réglée puis encaissée (elle ne se modifie plus ensuite).
            # / LAST: memberships and tickets are linked, the sale is paid and settled.
            if vente is not None:
                _vente_encaissee, produits_stock_negatif = (
                    _regler_et_encaisser_la_vente_de_caisse(
                        vente,
                        articles_panier,
                        moyen_paiement_code,
                    )
                )

        # Apres le bloc atomic : envoyer les billets par email via Celery.
        # Ne pas appeler dans le bloc atomic (si rollback, le mail partirait quand meme).
        # / After the atomic block: send tickets by email via Celery.
        # Do not call inside the atomic block (if rollback, email would still be sent).
        if reservations_billets:
            _envoyer_billets_par_email(reservations_billets)

        # Impression automatique des billets pour le PV BILLETTERIE
        # / Auto-print tickets for ticketing POS
        printer_de_ce_terminal = imprimante_du_terminal(request.user)
        if (
            reservations_billets
            and point_de_vente.comportement == PointDeVente.BILLETTERIE
            and printer_de_ce_terminal
        ):
            from BaseBillet.models import Ticket

            for reservation in reservations_billets:
                tickets_reservation = Ticket.objects.filter(
                    reservation=reservation,
                ).select_related("pricesold", "reservation__event")
                for ticket_obj in tickets_reservation:
                    imprimer_billet(
                        ticket_obj, reservation, reservation.event,
                        printer_de_ce_terminal,
                    )

        # Libelle du moyen pour l'ecran de succes / Method label for the success screen
        libelle_du_moyen_paiement = PAYMENT_METHOD_TRANSLATIONS.get(
            moyen_paiement_code, ""
        )

        context = {
            "currency_data": CURRENCY_DATA,
            "payment": donnees_paiement,
            "monnaie_name": state["place"]["monnaie_name"],
            "moyen_paiement": libelle_du_moyen_paiement,
            "deposit_is_present": consigne_dans_panier,
            "total": total_en_euros,
            "state": state,
            "original_payment": transaction_precedente,
            "uuid_transaction": str(uuid_transaction),
            "uuid_vente": _uuid_de_la_vente_du_paiement(uuid_transaction),
            "uuid_pv": str(point_de_vente.uuid),
            "produits_stock_negatif": produits_stock_negatif,
            # Avertissements du rattachement de carte (adhesion) : le caissier
            # doit savoir qu'une carte n'a pas ete rattachee, meme si la vente
            # a abouti. / Card-linking warnings: the cashier must know a card
            # was not attached, even though the sale went through.
            "avertissements_adhesion": adherent["avertissements"] if adherent else [],
        }
        return render(
            request, "laboutik/partial/hx_return_payment_success.html", context
        )

    # ------------------------------------------------------------------ #
    #  Flux de paiement : espèces                                         #
    #  Payment flow: cash                                                 #
    # ------------------------------------------------------------------ #

    def _payer_en_especes(
        self,
        request,
        state,
        donnees_paiement,
        articles_panier,
        total_en_euros,
        total_centimes,
        consigne_dans_panier,
        transaction_precedente,
        moyen_paiement_code,
        uuid_transaction_impose=None,
    ):
        """
        Paiement en espèces.
        Cash payment.

        LOCALISATION : laboutik/views.py

        Deux cas :
        1. Paiement exact (given_sum vide ou == 0) → succès immédiat
        2. Le caissier saisit la somme donnée → on calcule la monnaie à rendre

        Two cases:
        1. Exact payment (given_sum empty or == 0) → immediate success
        2. The cashier enters the given amount → we calculate the change
        """
        somme_donnee_en_centimes = donnees_paiement["given_sum"]

        # Recuperer le PV depuis les donnees de paiement (pour l'impression)
        # / Get the POS from payment data (for printing)
        uuid_pv = donnees_paiement.get("uuid_pv", "")
        point_de_vente = PointDeVente.objects.get(
            uuid=uuid_pv
        )

        # La somme est suffisante si :
        # - le caissier n'a rien saisi (= paiement exact, pas de monnaie à rendre)
        # - ou la somme donnée couvre le total
        # The amount is sufficient if:
        # - the cashier entered nothing (= exact payment, no change to give)
        # - or the given sum covers the total
        somme_est_suffisante = (
            somme_donnee_en_centimes == 0 or somme_donnee_en_centimes >= total_centimes
        )

        if somme_est_suffisante:
            ip_client = request.META.get("REMOTE_ADDR", "0.0.0.0")

            # Identifiant unique de ce paiement (cle d'idempotence si fournie)
            # / Unique ID for this payment (idempotency key when provided)
            uuid_transaction = uuid_transaction_impose or uuid_module.uuid4()

            # Séparer articles normaux et recharges
            # Separate normal articles and top-ups
            articles_normaux = [
                a
                for a in articles_panier
                if a["product"].methode_caisse not in METHODES_RECHARGE
            ]
            articles_recharge = [
                a
                for a in articles_panier
                if a["product"].methode_caisse in METHODES_RECHARGE
            ]
            reservations_billets = []

            # Validation amont du stock pour les articles normaux.
            # / Upstream stock validation for normal articles.
            erreurs_stock = _valider_stock_panier(articles_normaux)
            if erreurs_stock:
                return render(
                    request,
                    "laboutik/partial/hx_messages.html",
                    {
                        "action": "initUrlAddition();",
                        "msg_type": "warning",
                        "msg_content": _formater_erreurs_stock(erreurs_stock),
                    },
                    status=400,
                )

            # Resolution du wallet client AVANT le bloc atomic : _obtenir_ou_creer_wallet
            # peut faire un appel reseau Fedow (latence). Le faire DANS l'atomic
            # tiendrait un verrou DB pendant toute la latence reseau.
            # / Resolve the client wallet BEFORE the atomic block: _obtenir_ou_creer_wallet
            # may do a Fedow network call (latency). Doing it INSIDE the atomic would
            # hold a DB lock for the whole network latency.
            carte_client = None
            wallet_client = None
            if articles_recharge:
                tag_id_client = request.POST.get("tag_id", "").upper().strip()
                if not tag_id_client:
                    raise ValueError(_("Tag NFC client requis pour les recharges"))

                # Une carte inconnue en local est demandée à l'ancien Fedow (hors atomic).
                # / A card unknown locally is fetched from the old Fedow (outside atomic).
                try:
                    carte_client = trouver_ou_rapatrier_la_carte(tag_id_client)
                except CarteCashless.DoesNotExist:
                    context_erreur = {
                        "action": "initUrlAddition();",
                        "msg_type": "warning",
                        "msg_content": _("Carte inconnue"),
                        "selector_bt_retour": "#messages",
                    }
                    return render(request, "laboutik/partial/hx_messages.html", context_erreur)
                except (FedowInjoignable, CarteDUnLieuNonMigre) as refus_de_la_carte:
                    context_erreur = {
                        "action": "initUrlAddition();",
                        "msg_type": "warning",
                        "msg_content": refus_de_la_carte.message_pour_l_ecran,
                        "selector_bt_retour": "#messages",
                    }
                    return render(request, "laboutik/partial/hx_messages.html", context_erreur)
                wallet_client = _obtenir_ou_creer_wallet(carte_client)

            # Resolution du membre d'une adhesion AVANT le bloc atomic, pour la meme raison
            # de latence — et une de plus, qui pese lourd : cette resolution DECLARE le
            # membre a Fedow. Faite dans l'atomic, un rollback ferait disparaitre le user
            # local pendant que Fedow garde deja sa cle RSA ; au retry Fedow refuserait la
            # nouvelle cle, et cet email deviendrait indeclarable a vie.
            # / Resolve the membership's member BEFORE the atomic: it DECLARES the member to
            #   Fedow, and a rollback would drop the local user while Fedow keeps their key.
            try:
                adherent = _resoudre_adherent_hors_atomic(request, articles_normaux)
            except ValueError as erreur_adherent:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": f"{erreur_adherent}",
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request,
                    "laboutik/partial/hx_messages.html",
                    context_erreur,
                    status=400,
                )

            produits_stock_negatif = []
            # Créer les lignes articles en base (atomique)
            # Create article lines in DB (atomic)
            with db_transaction.atomic():
                # La vente du panier : ouverte en premier, encaissée en dernier, dans
                # la MEME transaction que les lignes. Un retour de consigne en espèces
                # est une vente AVOIR (argent rendu).
                # / The cart's sale: opened first, settled last, same transaction.
                # Panier vide (tous les articles ont été écartés à la lecture) : rien n'est
                # vendu, aucune vente n'est ouverte, et la caisse répond par un succès sans
                # rien écrire. Le service refuse une vente sans article.
                # / Empty cart: nothing is sold, no sale is opened, a success writing nothing.
                vente = None
                panier_vide = len(articles_panier) == 0
                if not panier_vide:
                    vente = _ouvrir_la_vente_de_caisse(
                        request,
                        point_de_vente,
                        uuid_transaction,
                        consigne_dans_panier,
                        carte_client,
                        adherent,
                        articles_panier,
                    )

                # Articles normaux (ventes, adhesions) → LigneArticle
                # Normal articles (sales, memberships) → LigneArticle
                lignes_normales = []
                if articles_normaux:
                    # Le stock sort à l'encaissement : la liste des stocks négatifs
                    # vient de `_regler_et_encaisser_la_vente_de_caisse`, plus bas.
                    # / Stock goes out at settlement: the list comes later.
                    lignes_normales, _stock_negatif_a_l_ecriture = (
                        _creer_lignes_articles(
                            articles_normaux,
                            moyen_paiement_code,
                            uuid_transaction=uuid_transaction,
                            point_de_vente=point_de_vente,
                            vente=vente,
                        )
                    )

                # Recharges AVANT les adhesions, et l'ordre compte.
                # `wallet_client` a ete resolu plus haut : pour une carte anonyme, c'est son
                # wallet ephemere. Or la fusion d'adhesion DETACHE ce wallet de la carte.
                # Recharger apres creditrait donc un wallet que plus rien ne reference —
                # argent inaccessible. En rechargeant d'abord, la fusion ramasse le solde
                # tout juste credite.
                # / Top-ups BEFORE memberships: the membership merge DETACHES the ephemeral
                #   wallet, so topping up after would credit an unreferenced wallet.
                if articles_recharge:
                    _executer_recharges(
                        articles_recharge,
                        wallet_client,
                        carte_client,
                        code_methode_paiement=moyen_paiement_code,
                        ip_client=ip_client,
                        point_de_vente=point_de_vente,
                        vente=vente,
                        uuid_transaction=uuid_transaction,
                    )

                # Adhesions → creer les Memberships et les rattacher aux LigneArticle
                # Memberships → create Membership records and link them to LigneArticle
                _creer_adhesions_depuis_panier(
                    request,
                    articles_normaux,
                    lignes_articles=lignes_normales,
                    adherent=adherent,
                )

                # Billets → creer Reservation + Tickets et rattacher aux LigneArticle
                # Tickets → create Reservation + Tickets and link them to LigneArticle
                reservations_billets = _creer_billets_depuis_panier(
                    request,
                    articles_normaux,
                    lignes_articles=lignes_normales,
                )

                # En DERNIER : la vente est réglée puis encaissée.
                # / LAST: the sale is paid and settled.
                if vente is not None:
                    _vente_encaissee, produits_stock_negatif = (
                        _regler_et_encaisser_la_vente_de_caisse(
                            vente, articles_panier, moyen_paiement_code
                        )
                    )

            # Apres le bloc atomic : envoyer les billets par email via Celery
            # / After the atomic block: send tickets by email via Celery
            if reservations_billets:
                _envoyer_billets_par_email(reservations_billets)

            # Impression automatique des billets pour le PV BILLETTERIE
            # / Auto-print tickets for ticketing POS
            printer_de_ce_terminal = imprimante_du_terminal(request.user)
            if (
                reservations_billets
                and point_de_vente.comportement == PointDeVente.BILLETTERIE
                and printer_de_ce_terminal
            ):
                for reservation in reservations_billets:
                    tickets_reservation = Ticket.objects.filter(
                        reservation=reservation,
                    ).select_related("pricesold", "reservation__event")
                    for ticket_obj in tickets_reservation:
                        imprimer_billet(
                            ticket_obj, reservation, reservation.event,
                            printer_de_ce_terminal,
                        )

            # Calculer la monnaie à rendre (en euros)
            # Calculate change to give back (in euros)
            donnees_paiement["give_back"] = 0
            if somme_donnee_en_centimes > total_centimes:
                donnees_paiement["give_back"] = (
                    somme_donnee_en_centimes - total_centimes
                ) / 100

            context = {
                "currency_data": CURRENCY_DATA,
                "payment": donnees_paiement,
                "monnaie_name": state["place"]["monnaie_name"],
                "moyen_paiement": PAYMENT_METHOD_TRANSLATIONS.get(
                    moyen_paiement_code, ""
                ),
                "deposit_is_present": consigne_dans_panier,
                "total": total_en_euros,
                "state": state,
                "original_payment": transaction_precedente,
                "uuid_transaction": str(uuid_transaction),
                "uuid_vente": _uuid_de_la_vente_du_paiement(uuid_transaction),
                "uuid_pv": str(point_de_vente.uuid),
                "produits_stock_negatif": produits_stock_negatif,
                # Avertissements du rattachement de carte (adhesion) : le caissier
                # doit savoir qu'une carte n'a pas ete rattachee, meme si la vente
                # a abouti. / Card-linking warnings: the cashier must know a card
                # was not attached, even though the sale went through.
                "avertissements_adhesion": adherent["avertissements"] if adherent else [],
            }
            return render(
                request, "laboutik/partial/hx_return_payment_success.html", context
            )

        # Somme insuffisante → ne rien faire (le JS gère la validation côté client)
        # Insufficient amount → do nothing (JS handles client-side validation)
        # « action » remet l'URL du formulaire sur moyens_paiement a la fermeture.
        # Sans elle, le prochain VALIDER repostait direct vers /payer/.
        # / "action" resets the form URL on close, or the next VALIDATE re-posts to /payer/.
        context_erreur = {
            "action": "initUrlAddition();",
            "msg_type": "warning",
            "msg_content": _("Il y a une erreur !"),
            "selector_bt_retour": "#messages",
        }
        return render(request, "laboutik/partial/hx_messages.html", context_erreur)

    # ------------------------------------------------------------------ #
    #  Flux de paiement : retour de consigne sur la carte du client        #
    #  Payment flow: deposit return onto the customer's card               #
    # ------------------------------------------------------------------ #

    def _rembourser_consigne_par_nfc(
        self,
        request,
        state,
        donnees_paiement,
        articles_panier,
        total_en_euros,
        point_de_vente,
        uuid_transaction_impose=None,
    ):
        """
        Rembourse une consigne sur la carte du client : une RECHARGE, pas un débit.
        / Refunds a deposit onto the customer's card: a TOP-UP, not a debit.

        LOCALISATION : laboutik/views.py

        POURQUOI UN FLUX A PART / WHY A SEPARATE FLOW :
        `_payer_par_nfc` cherche de quoi PRELEVER, en descendant une cascade d'assets.
        Un montant négatif n'a pas de sens pour elle : sa boucle s'arrête au premier
        tour (`reste_article <= 0`) et n'écrit rien du tout — ni débit, ni ligne, tout
        en affichant un écran de succès. Rendre de l'argent est l'opération inverse, et
        elle mérite son propre chemin, court et lisible.
        La V1 fait le même choix (`LaBoutik/webview/views.py`, `methode_CR` :
        `refill_wallet(abs(total))`).

        FLUX :
        1. Retrouver la carte présentée et son portefeuille (hors transaction : la
           résolution du portefeuille peut interroger Fedow par le réseau)
        2. Vérifier que la monnaie à créditer est désignée et qu'elle est locale
        3. Dans UNE transaction : créditer le portefeuille, puis écrire la ligne
           comptable (quantité négative, prix positif, total négatif, D13)

        Le crédit et la ligne sont dans la MÊME transaction, et ce n'est pas un détail :
        `TransactionService.creer_recharge` est une écriture en base, pas un appel
        réseau. Les séparer laisserait passer le cas « le client est crédité, la ligne
        comptable échoue » — de la monnaie créée sans trace.
        / The credit and the line share ONE transaction: creer_recharge is a local DB
          write, not a network call. Splitting them would allow credited money with no
          accounting trace.

        :param articles_panier: articles du panier, tous des retours de consigne
        :param total_en_euros: total déjà passé en valeur absolue par payer()
        :return: la réponse HTTP du POS
        """
        # --- 1. La carte présentée ---
        # / The tapped card.
        tag_id_client = request.POST.get("tag_id", "").upper().strip()
        if not tag_id_client:
            return self._refuser_le_retour_de_consigne(
                request, _("Carte du client requise pour rembourser une consigne.")
            )

        try:
            carte_client = trouver_ou_rapatrier_la_carte(tag_id_client)
        except CarteCashless.DoesNotExist:
            return self._refuser_le_retour_de_consigne(
                request, _("Carte inconnue.")
            )
        except (FedowInjoignable, CarteDUnLieuNonMigre) as refus_de_la_carte:
            return self._refuser_le_retour_de_consigne(
                request, refus_de_la_carte.message_pour_l_ecran
            )

        # Hors transaction : cette résolution peut interroger Fedow par le réseau.
        # / Outside the transaction: this may query Fedow over the network.
        wallet_client = _obtenir_ou_creer_wallet(carte_client)

        # --- 2. La monnaie à créditer ---
        # La règle vit dans `_asset_de_retour_consigne`, partagée avec l'écran qui
        # propose le bouton CASHLESS : les deux doivent dire la même chose, sinon le
        # caissier voit un bouton menant à un refus certain.
        # / The rule lives in _asset_de_retour_consigne, shared with the screen that
        #   offers the CASHLESS button: both must agree.
        asset_a_crediter, raison_du_refus = _asset_de_retour_consigne(articles_panier)
        if asset_a_crediter is None:
            return self._refuser_le_retour_de_consigne(request, raison_du_refus)

        # --- 3. Créditer, puis écrire la ligne — dans la même transaction ---
        # / Credit, then write the line — in the same transaction.
        ip_client = request.META.get("REMOTE_ADDR", "0.0.0.0")
        # Cle d'idempotence de payer() si fournie / idempotency key when provided
        uuid_transaction = uuid_transaction_impose or uuid_module.uuid4()
        montant_a_rendre_centimes = abs(_calculer_total_panier_centimes(articles_panier))

        with db_transaction.atomic():
            # Un retour de consigne est un remboursement : une vente AVOIR, sans vente
            # liée (le gobelet est anonyme, D11). Ouverte en premier, encaissée en
            # dernier, dans la même transaction que le crédit de la carte.
            # / A deposit return is a refund: a CREDIT NOTE sale, no linked sale.
            vente = ouvrir_vente(
                origine=SaleOrigin.LABOUTIK,
                nature=Vente.Nature.AVOIR,
                point_de_vente=point_de_vente,
                operateur=_operateur_de_la_caisse(request),
                client=carte_client.user,
                carte=carte_client,
                idempotency_key=str(uuid_transaction),
            )

            transaction_de_recredit = TransactionService.creer_recharge(
                sender_wallet=asset_a_crediter.wallet_origin,
                receiver_wallet=wallet_client,
                asset=asset_a_crediter,
                montant_en_centimes=montant_a_rendre_centimes,
                tenant=connection.tenant,
                ip=ip_client,
            )
            # La ligne du retour a une quantité négative et le prix POSITIF du gobelet
            # (D13) : son total est négatif. C'est ce total qui fait baisser le chiffre
            # d'affaires dans le rapport.
            # / The return line has a negative quantity and the cup's POSITIVE price
            #   (D13): its negative total lowers the revenue.
            _creer_lignes_articles(
                articles_panier,
                "nfc",
                asset_uuid=asset_a_crediter.uuid,
                carte=carte_client,
                wallet=wallet_client,
                uuid_transaction=uuid_transaction,
                point_de_vente=point_de_vente,
                vente=vente,
            )

            # Le règlement est copié de la transaction de recrédit : son montant (rendu,
            # donc négatif) et son identifiant. Jamais recalculé depuis les lignes.
            # / The payment is copied from the re-credit transaction, never from lines.
            ajouter_reglement(
                vente,
                moyen=PaymentMethod.LOCAL_EURO,
                montant=-transaction_de_recredit.amount,
                asset=asset_a_crediter.uuid,
                carte=carte_client,
                wallet=wallet_client,
                fedow_transaction_uuid=transaction_de_recredit.uuid,
            )
            encaisser_et_valider(vente)

        context = {
            "currency_data": CURRENCY_DATA,
            "payment": donnees_paiement,
            "monnaie_name": state["place"]["monnaie_name"],
            "moyen_paiement": PAYMENT_METHOD_TRANSLATIONS.get("nfc", ""),
            "deposit_is_present": True,
            "total": total_en_euros,
            "state": state,
            "original_payment": None,
            "uuid_transaction": str(uuid_transaction),
            "uuid_vente": _uuid_de_la_vente_du_paiement(uuid_transaction),
            "uuid_pv": str(point_de_vente.uuid),
            "produits_stock_negatif": [],
            "avertissements_adhesion": [],
        }
        return render(
            request, "laboutik/partial/hx_return_payment_success.html", context
        )

    def _refuser_le_retour_de_consigne(self, request, message):
        """
        Refuse un retour de consigne en 400, sans rien écrire en base.
        / Refuses a deposit return with 400, writing nothing.

        LOCALISATION : laboutik/views.py

        Tous les refus de ce flux passent par ici : le caissier doit toujours recevoir
        un message lisible plutôt qu'une erreur technique, et l'appelant doit rendre la
        main immédiatement.
        / Every refusal of this flow goes through here.
        """
        context_erreur = {
            "action": "initUrlAddition();",
            "msg_type": "warning",
            "msg_content": message,
            "selector_bt_retour": "#messages",
        }
        return render(
            request, "laboutik/partial/hx_messages.html", context_erreur, status=400
        )

    # ------------------------------------------------------------------ #
    #  Flux de paiement : NFC / cashless                                  #
    #  Payment flow: NFC / cashless                                       #
    # ------------------------------------------------------------------ #

    def _payer_par_nfc(
        self,
        request,
        state,
        donnees_paiement,
        articles_panier,
        total_en_euros,
        total_centimes,
        consigne_dans_panier,
        moyen_paiement_code,
        point_de_vente,
        uuid_transaction_impose=None,
    ):
        """
        Paiement NFC (cashless) via fedow_core — cascade multi-asset.
        NFC (cashless) payment via fedow_core — multi-asset cascade.

        LOCALISATION : laboutik/views.py

        Flux complet / Full flow:
        1. Gardes : recharges payantes, carte inconnue, wallet introuvable
        2. Préparer les soldes cascade disponibles (TNF → TLF → FED)
        3. Classifier les articles (fiduciaire, non-fiduciaire, adhésion, recharge)
        4. Vérifier soldes non-fiduciaires (tout ou rien)
        5. Boucle cascade article par article (fiduciaires + adhésions)
        6. Si complémentaire nécessaire → écran fonds insuffisants
        7. Bloc atomic : recharges, débits non-fidu, débits cascade, LigneArticle, adhésions
        8. Succès : afficher soldes multi-asset
        """
        from collections import OrderedDict

        # ================================================================ #
        #  GARDES (inchangées)                                              #
        #  GUARDS (unchanged)                                               #
        # ================================================================ #

        # GARDE : le paiement NFC est interdit si le panier contient des recharges PAYANTES (RE).
        # Les recharges gratuites (RC/TM) sont auto-creditees et ne bloquent pas le NFC.
        # / GUARD: NFC payment forbidden if cart has PAID top-ups (RE).
        # Free top-ups (RC/TM) are auto-credited and don't block NFC.
        if _panier_contient_recharges_payantes(articles_panier):
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _(
                    "Les recharges ne peuvent pas être payées en cashless"
                ),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # GARDE STOCK : même contrôle que pour espèces / CB / chèque.
        # Avant, le paiement NFC ne vérifiait pas le stock du tout :
        # un article épuisé et bloquant était vendu quand même.
        # On vérifie ici, avant tout débit (le débit legacy plus bas n'est pas remboursable).
        # Les recharges gratuites n'ont pas de stock : même filtre que dans payer().
        # / STOCK GUARD: same check as cash/card/cheque. NFC skipped it entirely before.
        # Done before any debit.
        articles_hors_recharges = []
        for article_du_panier in articles_panier:
            if article_du_panier["product"].methode_caisse not in METHODES_RECHARGE:
                articles_hors_recharges.append(article_du_panier)
        erreurs_stock = _valider_stock_panier(articles_hors_recharges)
        if erreurs_stock:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _formater_erreurs_stock(erreurs_stock),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        tag_id_client = request.POST.get("tag_id", "").upper().strip()

        # Chercher la carte client par tag_id
        # / Find client card by tag_id
        try:
            carte_client = trouver_ou_rapatrier_la_carte(tag_id_client)
        except CarteCashless.DoesNotExist:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _("Carte inconnue"),
                "selector_bt_retour": "#messages",
            }
            return render(request, "laboutik/partial/hx_messages.html", context_erreur)
        except (FedowInjoignable, CarteDUnLieuNonMigre) as refus_de_la_carte:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": refus_de_la_carte.message_pour_l_ecran,
                "selector_bt_retour": "#messages",
            }
            return render(request, "laboutik/partial/hx_messages.html", context_erreur)

        # Déterminer le wallet client (get or create éphémère si besoin)
        # / Determine client wallet (get or create ephemeral if needed)
        wallet_client = _obtenir_ou_creer_wallet(carte_client)

        # GARDE ADHESION, LE PLUS TOT POSSIBLE : si le panier contient une adhesion, on
        # verifie DES MAINTENANT qu'on sait qui est le membre — avant le moindre debit.
        # Sans cette garde, une carte anonyme payait l'adhesion, le wallet etait debite, la
        # LigneArticle creee… et aucune Membership n'etait enregistree : le client payait
        # une adhesion qui n'existait pas, en silence.
        # Cette etape ne fait AUCUN appel reseau et n'ecrit rien d'irreversible : on peut
        # donc encore refuser proprement. La declaration au reseau, elle, attendra la
        # derniere seconde avant la transaction (voir plus bas).
        # / MEMBERSHIP GUARD, AS EARLY AS POSSIBLE: before any debit, check we know who the
        #   member is. Without it, an anonymous card paid for a membership, the wallet was
        #   debited, the sale line created… and no Membership recorded — the customer paid
        #   for a membership that never existed, silently.
        try:
            adherent_identifie = _identifier_adherent(request, articles_panier)
        except ValueError as erreur_adherent:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": f"{erreur_adherent}",
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # ================================================================ #
        #  PHASE 1 : Préparer les soldes cascade fiduciaire disponibles     #
        #  PHASE 1: Prepare available fiduciary cascade balances             #
        # ================================================================ #

        tenant_courant = connection.tenant

        # Récupérer tous les assets accessibles du tenant (propres + fédérés)
        # / Get all accessible assets for the tenant (own + federated)
        assets_accessibles = AssetService.obtenir_assets_accessibles(tenant_courant)

        # Construire la cascade : pour chaque catégorie dans l'ordre fixe,
        # le 1er asset accessible et son solde (voir _soldes_de_la_cascade_fiduciaire).
        # has_any_fiduciary_asset : le lieu a-t-il AU MOINS une monnaie de la cascade,
        # même à solde nul ?
        # / Build cascade: first accessible asset per category and its balance.
        #   has_any_fiduciary_asset: does the venue have at least one cascade asset?
        soldes_cascade = _soldes_de_la_cascade_fiduciaire(
            wallet_client, assets_accessibles
        )
        has_any_fiduciary_asset = assets_accessibles.filter(
            category__in=ORDRE_CASCADE_FIDUCIAIRE,
        ).exists()

        # ================================================================ #
        #  PHASE 2 : Classifier les articles                                #
        #  PHASE 2: Classify articles                                       #
        # ================================================================ #

        articles_fiduciaires = []
        articles_non_fiduciaires = []
        articles_adhesion = []
        articles_recharge_gratuite = []
        # Adhesions payees en points : debitees avec les articles non fiduciaires,
        # et creees avec les autres adhesions (phase 7e).
        # / Memberships paid in points: debited as non-fiduciary, created in 7e.
        adhesions_payees_en_points = []

        for article in articles_panier:
            produit = article["product"]
            prix_obj = article["price"]
            methode = produit.methode_caisse

            # Le tarif en points passe en PREMIER : une adhesion a 300 points ne
            # doit jamais partir dans la cascade des euros.
            # / Points price FIRST: a points membership must never reach the euro cascade.
            if _tarif_est_en_points(prix_obj):
                # La monnaie doit exister et avoir un moyen de paiement connu,
                # AVANT tout debit : un tarif en points sans monnaie, ou d'une
                # categorie absente du mapping, n'est jamais enregistre en euros.
                # / The currency must exist and map to a payment method, before any debit.
                monnaie_du_tarif_est_acceptee = (
                    prix_obj.asset is not None
                    and prix_obj.asset.category in MAPPING_ASSET_CATEGORY_PAYMENT_METHOD
                )
                if not monnaie_du_tarif_est_acceptee:
                    context_erreur = {
                        "action": "initUrlAddition();",
                        "msg_type": "warning",
                        "msg_content": _("Cette monnaie n'est pas acceptée à la caisse."),
                        "selector_bt_retour": "#messages",
                    }
                    return render(
                        request,
                        "laboutik/partial/hx_messages.html",
                        context_erreur,
                        status=400,
                    )
                # Prix non-fiduciaire (TIM, FID) : débit direct sur l'asset du prix
                # / Non-fiduciary price (TIM, FID): direct debit on the price's asset
                articles_non_fiduciaires.append(article)
                if produit.categorie_article == Product.ADHESION:
                    adhesions_payees_en_points.append(article)
            elif produit.categorie_article == Product.ADHESION:
                # Adhésion en euros : cascade fiduciaire
                # / Euro membership: fiduciary cascade
                articles_adhesion.append(article)
            elif methode in METHODES_RECHARGE_GRATUITES:
                # RC (cadeau) ou TM (temps) : crédit gratuit, pas de débit
                # / RC (gift) or TM (time): free credit, no debit
                articles_recharge_gratuite.append(article)
            else:
                # Vente classique fiduciaire (VT ou tout autre type)
                # / Standard fiduciary sale (VT or any other type)
                articles_fiduciaires.append(article)

        # Les articles fiduciaires + adhésions utilisent la cascade
        # / Fiduciary articles + memberships use the cascade
        articles_pour_cascade = articles_fiduciaires + articles_adhesion

        # Vérifier qu'il existe au moins un asset fiduciaire si on a des articles cascade
        # / Check that at least one fiduciary asset exists if we have cascade articles
        if articles_pour_cascade and not has_any_fiduciary_asset:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _("Monnaie locale non configurée"),
                "selector_bt_retour": "#messages",
            }
            return render(request, "laboutik/partial/hx_messages.html", context_erreur)

        # ================================================================ #
        #  PHASE 3 : Vérifier soldes non-fiduciaires (tout ou rien)         #
        #  PHASE 3: Check non-fiduciary balances (all or nothing)           #
        # ================================================================ #

        # Le solde est compare a la SOMME du panier, monnaie par monnaie : deux
        # articles a 300 points demandent 600 points, meme si chacun passe seul.
        # / The balance is compared to the cart SUM, currency by currency.
        montant_necessaire_par_asset = OrderedDict()
        for article_nf in articles_non_fiduciaires:
            asset_cible = article_nf["price"].asset
            montant_de_l_article = article_nf["prix_centimes"] * article_nf["quantite"]
            if asset_cible not in montant_necessaire_par_asset:
                montant_necessaire_par_asset[asset_cible] = 0
            montant_necessaire_par_asset[asset_cible] += montant_de_l_article

        for asset_cible, montant_necessaire in montant_necessaire_par_asset.items():
            solde_nf = WalletService.obtenir_solde(
                wallet=wallet_client, asset=asset_cible
            )
            if solde_nf < montant_necessaire:
                montant_manquant_nf = (montant_necessaire - solde_nf) / 100
                donnees_paiement["missing"] = montant_manquant_nf
                context_insuffisant = {
                    "currency_data": CURRENCY_DATA,
                    "payment": donnees_paiement,
                    "card": {"name": carte_client.number},
                    # Numero imprime (jamais le tag NFC) et soldes en pastilles
                    # / Printed number (never the NFC tag) and balances as pills
                    "carte_ref": carte_client.number,
                    "soldes": _soldes_locaux_pour_affichage(wallet_client),
                    "monnaie_name": asset_cible.name,
                    # Il manque des points : le popup affiche leur nom, et ne
                    # propose aucun complement (ni especes, ni CB, ni 2e carte).
                    # / Missing points: the popup shows their name, no complement.
                    "nom_monnaie_du_panier_en_points": asset_cible.name,
                    "payments_accepted": {
                        "accepte_especes": False,
                        "accepte_carte_bancaire": False,
                    },
                    "uuid_transaction": "",
                }
                return render(
                    request,
                    "laboutik/partial/hx_funds_insufficient.html",
                    context_insuffisant,
                )

        # ================================================================ #
        #  PHASE 4 : Boucle cascade article par article                     #
        #  PHASE 4: Cascade loop article by article                         #
        # ================================================================ #

        # lignes_nfc : tuples (article_dict, asset_ou_none, amount_centimes, payment_method_code)
        # asset=None signifie « reste à payer en complémentaire ».
        # / asset=None means "remainder to pay as complement".
        lignes_nfc = []
        soldes_restants = OrderedDict()
        for asset_cascade, solde_cascade in soldes_cascade.items():
            soldes_restants[asset_cascade] = solde_cascade

        # Collecter les assets débités pour l'affichage final
        # / Collect debited assets for final display
        assets_debites = set()

        # Accumulateur des débits par asset pour l'affichage complémentaire
        # {asset: montant_total_debite_en_centimes}
        # / Accumulator of debits per asset for complement display
        debits_par_asset_pour_affichage = OrderedDict()

        for article_cascade in articles_pour_cascade:
            montant_total_article = (
                article_cascade["prix_centimes"] * article_cascade["quantite"]
            )
            reste_article = montant_total_article

            for asset_courant, solde_courant in soldes_restants.items():
                if reste_article <= 0:
                    break
                if solde_courant <= 0:
                    continue

                debit_sur_cet_asset = min(solde_courant, reste_article)
                payment_method_pour_asset = MAPPING_ASSET_CATEGORY_PAYMENT_METHOD[
                    asset_courant.category
                ]
                lignes_nfc.append(
                    (
                        article_cascade,
                        asset_courant,
                        debit_sur_cet_asset,
                        payment_method_pour_asset,
                    )
                )
                soldes_restants[asset_courant] -= debit_sur_cet_asset
                reste_article -= debit_sur_cet_asset
                assets_debites.add(asset_courant)

                # Accumuler le débit pour l'affichage complémentaire
                # / Accumulate debit for complement display
                if asset_courant not in debits_par_asset_pour_affichage:
                    debits_par_asset_pour_affichage[asset_courant] = 0
                debits_par_asset_pour_affichage[asset_courant] += debit_sur_cet_asset

            # S'il reste un montant non couvert → ligne complémentaire (asset=None)
            # / If there's an uncovered amount → complement line (asset=None)
            if reste_article > 0:
                lignes_nfc.append((article_cascade, None, reste_article, None))

        # ================================================================ #
        #  PHASE 5 : Calculer le total complémentaire                       #
        #  PHASE 5: Calculate complement total                              #
        # ================================================================ #

        total_complementaire = 0
        for _art, asset_ligne, amount_ligne, _pm in lignes_nfc:
            if asset_ligne is None:
                total_complementaire += amount_ligne

        # ================================================================ #
        #  CRAN LEGACY (C2) : FED + TLF fédérés du réseau comme cran de cascade  #
        # ================================================================ #
        # Après les monnaies locales, AVANT le complément. On regarde si le legacy (FED + TLF
        # fédérés, lu FRAIS sur Fedow) couvre TOUT le reste du panier. Si oui → sortie « couverte » :
        # le débit part à la validation (PHASE 7, hors atomic). Sinon, on ne touche à rien et le
        # complément reste (le legacy PARTIEL sera géré par payer_complementaire — C2.3).
        # / LEGACY tier: after locals, before complement. If the fresh legacy balance covers ALL the
        # remainder → "covered" sale (debit at validation). Otherwise keep the complement.
        # Le FED est lu à chaque vente, même si le local couvre tout : Lespass n'en a
        # aucune copie, et l'écran de succès affiche le solde total de la carte. Sa
        # lecture est dégradée en silence : Fedow en panne ne bloque pas une vente payée
        # en local.
        # / FED is read on every sale, even when local covers all: Lespass has no copy,
        # and the success screen shows the card's total. Fedow down never blocks a sale.
        legacy_couvre_tout = False
        montant_legacy = 0
        depensable_legacy, legacy_disponible = lire_depensable_fed_frais(carte_client)
        if total_complementaire > 0 and legacy_disponible and depensable_legacy > 0:
            # Le legacy couvre ce qu'il peut (tout ou une PARTIE) ; le reste ira au complément.
            # / Legacy covers what it can (all or PART); the rest goes to the complement.
            montant_legacy = min(depensable_legacy, total_complementaire)
            total_complementaire -= montant_legacy
            if total_complementaire == 0:
                # Couvert entièrement (locaux + legacy) → sortie « couverte » : débit à la
                # validation (PHASE 7), on saute l'écran complément.
                # / Fully covered → "covered" sale: debit at validation (PHASE 7).
                legacy_couvre_tout = True
            # Sinon : legacy PARTIEL → l'écran complément s'affiche avec le reste réduit. Le
            # débit FED partiel se fera dans payer_complementaire (qui re-lit le FED frais).
            # / Otherwise: PARTIAL legacy → complement screen shows the reduced remainder; the
            # partial FED debit happens in payer_complementaire (which re-reads fresh FED).

        # =====================================================Type d'actif=========== #
        #  PHASE 6 : Si complémentaire > 0 → écran fonds insuffisants       #
        #  PHASE 6: If complement > 0 → insufficient funds screen           #
        # ================================================================ #

        if total_complementaire > 0:
            # Phase 6 : complémentaire nécessaire → afficher l'écran de choix
            # / Phase 6: complement needed → show choice screen

            import json as json_module

            # Préparer le détail cascade pour l'affichage
            # / Prepare cascade detail for display
            detail_cascade_affichage = []
            for asset_debite, montant_debite in debits_par_asset_pour_affichage.items():
                detail_cascade_affichage.append(
                    {
                        "name": asset_debite.name,
                        "montant_euros": f"{montant_debite / 100:.2f}",
                    }
                )

            # Le legacy PARTIEL (FED + TLF fédérés) couvre `montant_legacy` du reste : on l'affiche
            # dans le détail pour que le caissier voie ce qui est pris sur le réseau. Le débit réel
            # se fera à la validation (payer_complementaire, re-lecture fraîche du FED).
            # / Partial legacy covers `montant_legacy` of the remainder: show it in the detail.
            # Le FED s'affiche « TiBillet » partout (caisse, Mon compte) : nom de marque, non
            # traduit. / FED is shown as "TiBillet" everywhere: a brand name, not translated.
            if montant_legacy > 0:
                detail_cascade_affichage.append(
                    {
                        "name": "TiBillet",
                        "montant_euros": f"{montant_legacy / 100:.2f}",
                    }
                )

            # Sérialiser les données cascade pour propagation via hidden fields
            # / Serialize cascade data for propagation via hidden fields
            cascade_json = json_module.dumps(
                [
                    [str(asset.uuid), montant]
                    for asset, montant in debits_par_asset_pour_affichage.items()
                ]
            )

            total_nfc = sum(debits_par_asset_pour_affichage.values())

            # Le « Payé par la carte » de l'écran compte aussi le FED, sinon l'addition
            # (total - payé = reste) ne tombe pas juste. Le champ caché total_nfc_carte1
            # reste le montant local.
            # / The shown "paid by card" includes FED, so the sum adds up. The hidden
            # total_nfc_carte1 field stays the local amount.
            total_affiche_carte1 = total_nfc + montant_legacy

            context_complement = {
                "action": "initUrlAddition();",
                "tag_id_carte1": tag_id_client,
                # Affiche a l'ecran a la place du tag NFC. / Shown instead of the NFC tag.
                "numero_imprime_carte1": carte_client.number,
                "detail_cascade": detail_cascade_affichage,
                "cascade_carte1_json": cascade_json,
                "total_nfc_carte1": total_nfc,
                "total_nfc_carte1_euros": f"{total_affiche_carte1 / 100:.2f}",
                "total_panier_euros": f"{total_centimes / 100:.2f}",
                "reste_euros": f"{total_complementaire / 100:.2f}",
                "accepte_especes": point_de_vente.accepte_especes,
                "accepte_carte_bancaire": point_de_vente.accepte_carte_bancaire,
                "autoriser_2eme_carte": True,
            }
            return render(
                request,
                "laboutik/partial/hx_complement_paiement.html",
                context_complement,
            )

        # ================================================================ #
        #  PHASE 7 : Bloc atomic complet (pas de complémentaire)            #
        #  PHASE 7: Full atomic block (no complement)                       #
        # ================================================================ #

        ip_client = request.META.get("REMOTE_ADDR", "0.0.0.0")
        # Cle d'idempotence de payer() si fournie / idempotency key when provided
        uuid_transaction = uuid_transaction_impose or uuid_module.uuid4()

        # ----- Débit LEGACY (HORS atomic : c'est un appel réseau) -----
        # Si le legacy couvre tout le reste, on le débite MAINTENANT, avant le bloc atomic local.
        # Fedow fait sa cascade (TLF fédérés → FED) et renvoie les transactions ; on les répartit
        # sur les articles non couverts en gardant chaque moyen DISTINCT (LOCAL_EURO vs STRIPE_FED).
        # Échec (solde baissé entre lecture et débit, réseau) → fail-fast : AUCUN débit local, on
        # invite à rescanner (le solde fait foi). On n'entre dans l'atomic qu'après un débit réussi.
        # / LEGACY debit (OUTSIDE atomic: network call). If it covers all the remainder, debit now.
        # Fail-fast on error: no local debit, ask to rescan.
        lignes_legacy = []
        transactions_legacy = []
        if legacy_couvre_tout:
            # Juste avant le debit reseau : l'addition de table n'a pas bouge (autre terminal).
            # / Right before the network debit: the table bill has not moved.
            reponse_addition_qui_a_bouge = _refus_si_l_addition_a_bouge_avant_le_debit(
                request, articles_panier
            )
            if reponse_addition_qui_a_bouge is not None:
                return reponse_addition_qui_a_bouge
            lignes_complement = [t for t in lignes_nfc if t[1] is None]
            try:
                transactions_legacy = _debiter_legacy(
                    carte_client,
                    _tag_de_la_carte_qui_signe(request),
                    montant_legacy,
                    uuid_transaction,
                )
            except Exception as erreur_legacy:
                logger.warning(f"Débit legacy échoué (rescan demandé) : {erreur_legacy}")
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _("Le solde du réseau a changé, rescannez la carte"),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request, "laboutik/partial/hx_messages.html", context_erreur, status=409
                )
            lignes_legacy = _repartir_legacy_sur_articles(
                lignes_complement, transactions_legacy
            )
            # Les parts complément (asset=None) sont désormais couvertes par le legacy : on les
            # retire de lignes_nfc pour qu'elles ne soient ni recréées en double, ni laissées impayées.
            # / The complement parts are now covered by legacy: drop them from lignes_nfc.
            lignes_nfc = [t for t in lignes_nfc if t[1] is not None]

        # Le journal d'incident du débit legacy, préparé ici, JUSTE APRÈS le débit : le
        # débit du réseau est déjà fait et ne s'annule pas. Si la suite échoue
        # (déclaration de l'adhérent au réseau, solde local insuffisant, égalité de la
        # vente rompue, erreur dans le bloc atomic), l'argent est prélevé sur le réseau
        # sans vente ni ligne : ce message permet de le régulariser à la main (montant,
        # carte, uuid de chaque transaction du réseau). Chaque sortie y ajoute sa cause.
        # / The legacy-debit incident log, prepared RIGHT AFTER the debit: if anything
        #   after fails, the network money is taken without a sale; this message allows a
        #   manual fix. Each exit appends its cause.
        message_d_incident_legacy = ""
        if legacy_couvre_tout and lignes_legacy:
            uuids_des_transactions_legacy = []
            for transaction_legacy in transactions_legacy:
                uuids_des_transactions_legacy.append(str(transaction_legacy[3]))
            message_d_incident_legacy = (
                f"INCIDENT legacy débité sans LigneArticle — "
                f"uuid_transaction={uuid_transaction} carte={carte_courte(carte_client.tag_id)} "
                f"montant_legacy={montant_legacy} "
                f"transactions_legacy={', '.join(uuids_des_transactions_legacy)} : "
                f"régularisation manuelle requise."
            )

        # DECLARATION DU MEMBRE AU RESEAU — le plus tard possible, et hors transaction.
        # Hors transaction : un appel reseau sous verrou DB le tient pendant toute la
        # latence, et un rollback ferait disparaitre le membre local pendant que le reseau
        # garde deja sa cle RSA — cet email deviendrait indeclarable a vie.
        # Le plus tard possible : le debit du segment legacy, juste au-dessus, part sur le
        # reseau et NE SE REMBOURSE PAS. Declarer avant lui exposerait a un etat ou la carte
        # est liee sur le reseau alors que la vente s'arrete sur un solde insuffisant.
        # Si la declaration echoue APRES ce debit, le caissier doit le savoir : la carte
        # est debitee sans adhesion, et relancer le paiement la debiterait une 2e fois.
        # / DECLARE THE MEMBER TO THE NETWORK — as late as possible, outside the transaction.
        #   Outside: a network call under a DB lock holds it for the whole latency, and a
        #   rollback would drop the local member while the network keeps their RSA key.
        #   As late as possible: the legacy debit just above CANNOT be refunded.
        #   If it fails AFTER that debit, the cashier is told not to retry.
        adherent = None
        if adherent_identifie is not None:
            user_adhesion, carte_adhesion = adherent_identifie
            try:
                adherent = _declarer_adherent_au_reseau(
                    user_adhesion, carte_adhesion, ip_client
                )
            except ValueError as erreur_adherent:
                message_pour_le_caissier = f"{erreur_adherent}"
                if message_d_incident_legacy:
                    logger.error(
                        f"{message_d_incident_legacy} "
                        f"Déclaration de l'adhérent au réseau refusée : {erreur_adherent}"
                    )
                    message_pour_le_caissier = _(
                        "ATTENTION : la carte a été débitée de %(montant)s sur le "
                        "réseau, mais l'adhésion n'a pas été enregistrée. Ne relancez "
                        "pas le paiement : la carte serait débitée une deuxième fois. "
                        "Prévenez un responsable du lieu pour régulariser."
                    ) % {"montant": euros_a_la_francaise(montant_legacy)}
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": message_pour_le_caissier,
                    "selector_bt_retour": "#messages",
                }
                if message_d_incident_legacy:
                    context_erreur["msg_type"] = "error"
                return render(
                    request,
                    "laboutik/partial/hx_messages.html",
                    context_erreur,
                    status=400,
                )
            except Exception as erreur_imprevue_de_declaration:
                # Toute AUTRE erreur de la declaration : on journalise l'incident du
                # debit legacy, puis on relaie l'exception (500 volontaire, visible
                # dans Sentry).
                # / Any OTHER declaration error: log the legacy-debit incident, re-raise.
                if message_d_incident_legacy:
                    logger.error(
                        f"{message_d_incident_legacy} Exception imprévue pendant la "
                        f"déclaration de l'adhérent : {erreur_imprevue_de_declaration}"
                    )
                raise

        try:
            with db_transaction.atomic():
                # ----- 7.0) Ouvrir la vente du paiement -----
                # Une seule vente pour tout le panier : articles en euros, en points,
                # recharges cadeau. La clé d'idempotence est l'identifiant du paiement,
                # le même que sur les lignes : un rejeu retrouve cette vente.
                # Panier en points (une seule monnaie, voir _monnaie_du_panier) : la vente
                # est tenue dans cette monnaie (`unite` = son uuid), sinon en euros.
                # Le client : l'adhérent identifié, sinon le titulaire de la carte.
                # Panier vide (tous les articles ont été écartés à la lecture) : rien
                # n'est vendu, aucune vente n'est ouverte, et la caisse répond par un
                # succès sans rien écrire. Le service refuse une vente sans article.
                # / One sale for the whole cart. The payment id is its idempotency key.
                #   Points cart: the sale's unit is the points currency.
                #   Empty cart: no sale is opened, a success writing nothing.
                unite_de_la_vente = "EUR"
                if articles_non_fiduciaires:
                    monnaie_du_panier_en_points = articles_non_fiduciaires[0]["price"].asset
                    unite_de_la_vente = str(monnaie_du_panier_en_points.uuid)

                client_de_la_vente = carte_client.user
                if adherent is not None:
                    client_de_la_vente = adherent["user"]

                vente = None
                panier_vide = len(articles_panier) == 0
                # Table avec une addition : on encaisse la vente de l'addition.
                # Une addition est toujours en euros (services_table.py refuse
                # les tarifs en points).
                # / Table with a bill: settle the bill's sale (always in euros).
                table_de_l_addition, vente_de_l_addition = _addition_de_table_postee(
                    request.POST
                )
                if not panier_vide and vente_de_l_addition is not None:
                    vente = reprendre_la_vente_de_l_addition(
                        table_de_l_addition,
                        vente_de_l_addition,
                        _total_de_l_addition_lu(articles_panier),
                        idempotency_key=str(uuid_transaction),
                        client=client_de_la_vente,
                        carte=carte_client,
                    )
                elif not panier_vide:
                    vente = ouvrir_vente(
                        origine=SaleOrigin.LABOUTIK,
                        nature=Vente.Nature.VENTE,
                        unite=unite_de_la_vente,
                        point_de_vente=point_de_vente,
                        operateur=_operateur_de_la_caisse(request),
                        client=client_de_la_vente,
                        carte=carte_client,
                        idempotency_key=str(uuid_transaction),
                        table=table_de_l_addition,
                    )

                # ----- 7a) Crédits recharges gratuites AVANT les débits -----
                # Les recharges sont des articles de la MÊME vente, avec l'identifiant
                # du paiement sur leurs lignes.
                # / Free top-up credits BEFORE debits, items of the SAME sale.
                if articles_recharge_gratuite:
                    _executer_recharges(
                        articles_recharge_gratuite,
                        wallet_client,
                        carte_client,
                        code_methode_paiement="gift",
                        ip_client=ip_client,
                        point_de_vente=point_de_vente,
                        vente=vente,
                        uuid_transaction=uuid_transaction,
                    )

                # ----- 7b) Débits non-fiduciaires (direct sur asset du prix) -----
                # Une transaction par article, et un règlement par transaction : son
                # montant et son uuid sont COPIÉS de la transaction renvoyée.
                # / Non-fiduciary debits: one transaction per item, one payment per
                #   transaction, copied from the returned transaction.
                lignes_non_fidu = []
                for article_nf in articles_non_fiduciaires:
                    asset_nf_cible = article_nf["price"].asset
                    montant_nf = article_nf["prix_centimes"] * article_nf["quantite"]
                    transaction_en_points = TransactionService.creer_vente(
                        sender_wallet=wallet_client,
                        receiver_wallet=asset_nf_cible.wallet_origin,
                        asset=asset_nf_cible,
                        montant_en_centimes=montant_nf,
                        tenant=tenant_courant,
                        card=carte_client,
                        ip=ip_client,
                    )
                    pm_nf = MAPPING_ASSET_CATEGORY_PAYMENT_METHOD[
                        asset_nf_cible.category
                    ]
                    ajouter_reglement(
                        vente,
                        moyen=pm_nf,
                        montant=transaction_en_points.amount,
                        asset=asset_nf_cible.uuid,
                        carte=carte_client,
                        wallet=wallet_client,
                        fedow_transaction_uuid=transaction_en_points.uuid,
                    )
                    lignes_non_fidu.append(
                        (article_nf, asset_nf_cible, montant_nf, pm_nf)
                    )
                    assets_debites.add(asset_nf_cible)

                # ----- 7c) Débits fiduciaires cascade -----
                # Regrouper par asset pour faire 1 seule TransactionService.creer_vente par asset.
                # / Group by asset to make 1 single TransactionService.creer_vente per asset.
                debits_par_asset = OrderedDict()
                for _art_c, asset_c, amount_c, _pm_c in lignes_nfc:
                    if asset_c is not None:
                        if asset_c not in debits_par_asset:
                            debits_par_asset[asset_c] = 0
                        debits_par_asset[asset_c] += amount_c

                # Un règlement par transaction : son montant et son uuid sont COPIÉS de
                # la transaction renvoyée, jamais recalculés depuis les parts. Jetons
                # cadeau : règlement « jetons » (LG), un vrai règlement (il solde la
                # dette du lieu, D8 bis).
                # / One payment per transaction, copied from it. Gift tokens: LG payment.
                for asset_a_debiter, total_debit_asset in debits_par_asset.items():
                    transaction_de_la_monnaie = TransactionService.creer_vente(
                        sender_wallet=wallet_client,
                        receiver_wallet=asset_a_debiter.wallet_origin,
                        asset=asset_a_debiter,
                        montant_en_centimes=total_debit_asset,
                        tenant=tenant_courant,
                        card=carte_client,
                        ip=ip_client,
                    )
                    ajouter_reglement(
                        vente,
                        moyen=MAPPING_ASSET_CATEGORY_PAYMENT_METHOD[
                            asset_a_debiter.category
                        ],
                        montant=transaction_de_la_monnaie.amount,
                        asset=asset_a_debiter.uuid,
                        carte=carte_client,
                        wallet=wallet_client,
                        fedow_transaction_uuid=transaction_de_la_monnaie.uuid,
                    )

                # ----- 7c bis) Règlements du débit legacy (fait plus haut, hors atomic) -----
                # Un règlement par transaction du réseau, lu dans `transactions_legacy` et
                # non dans les parts (une part a perdu le lien avec sa transaction). La
                # transaction vit sur le serveur Fedow distant : son uuid va dans
                # `reference_externe` (`fedow_transaction_uuid` est réservé aux
                # transactions `fedow_core` locales).
                # / One payment per network transaction, read from transactions_legacy.
                #   Remote transaction: its uuid goes to reference_externe.
                for transaction_legacy in transactions_legacy:
                    asset_legacy_uuid = transaction_legacy[0]
                    montant_legacy_de_la_transaction = transaction_legacy[1]
                    moyen_legacy = transaction_legacy[2]
                    uuid_de_la_transaction_legacy = transaction_legacy[3]
                    ajouter_reglement(
                        vente,
                        moyen=moyen_legacy,
                        montant=montant_legacy_de_la_transaction,
                        asset=asset_legacy_uuid,
                        carte=carte_client,
                        reference_externe=str(uuid_de_la_transaction_legacy),
                    )

                # ----- 7d) Créer toutes les LigneArticle (non-fidu + cascade locale + legacy) -----
                # Les lignes_legacy sont les débits FED/TLF fédérés faits plus haut, hors
                # atomic. Une ligne par article : ses débits sont additionnés.
                # / Create the LigneArticle (non-fidu + local cascade + legacy debits),
                #   one line per item: its debits are summed.
                toutes_les_lignes_pre_calculees = (
                    lignes_non_fidu + lignes_nfc + lignes_legacy
                )
                produits_stock_negatif = []
                lignes_creees = _creer_lignes_articles_cascade(
                    lignes_pre_calculees=toutes_les_lignes_pre_calculees,
                    uuid_transaction=uuid_transaction,
                    point_de_vente=point_de_vente,
                    vente=vente,
                )

                # ----- 7e) Adhésions : créer Membership, rattacher à la 1ère LigneArticle -----
                # Adhesions payees en euros (cascade) et en points (non fiduciaires).
                # / Memberships: create Membership, link to first LigneArticle
                adhesions_a_creer = articles_adhesion + adhesions_payees_en_points
                if adhesions_a_creer:
                    # Construire index LigneArticle par product_uuid
                    # / Build LigneArticle index by product_uuid
                    lignes_par_product = {}
                    for ligne_creee in lignes_creees:
                        product_uuid_str = str(
                            ligne_creee.pricesold.productsold.product.uuid
                        )
                        if product_uuid_str not in lignes_par_product:
                            lignes_par_product[product_uuid_str] = ligne_creee

                    # Le membre vient de la resolution faite hors transaction, PAS de
                    # `carte_client.user` : une carte anonyme y valait None, et
                    # `_creer_ou_renouveler_adhesion(None)` rendait None — le wallet etait
                    # debite et la ligne creee, mais aucune adhesion n'existait.
                    # / The member comes from the resolution done outside the transaction,
                    #   NOT from carte_client.user, which was None for an anonymous card.
                    membre_adhesion = adherent["user"]

                    # La fusion locale du wallet ephemere passe APRES les debits (7b/7c) :
                    # ceux-ci s'appuient sur `wallet_client`, qui EST le wallet ephemere de
                    # la carte. Fusionner avant les detacherait de leur source.
                    # / The local merge runs AFTER the debits, which rely on wallet_client —
                    #   the card's ephemeral wallet. Merging first would detach their source.
                    if adherent["fusion_locale_autorisee"] and carte_client is not None:
                        try:
                            CarteService.lier_a_user(
                                qrcode_uuid=carte_client.uuid,
                                user=membre_adhesion,
                                ip=ip_client,
                            )
                        except (
                            CarteIntrouvable,
                            CarteDejaLiee,
                            UserADejaCarte,
                            SoldeInsuffisant,
                        ) as erreur_liaison:
                            logger.warning(
                                f"Adhesion POS NFC : fusion locale de la carte "
                                f"{carte_courte(carte_client.tag_id)} impossible : {erreur_liaison}"
                            )
                            adherent["avertissements"].append(_(
                                "La carte n'a pas pu etre rattachee au membre. L'adhesion "
                                "est bien enregistree, le solde de la carte est intact."
                            ))

                    for article_ad in adhesions_a_creer:
                        membership = _creer_ou_renouveler_adhesion(
                            membre_adhesion,
                            article_ad["product"],
                            article_ad["price"],
                            newsletter=_le_client_accepte_la_newsletter(request),
                        )
                        # Payee en points : l'adhesion garde le moyen NON_MONETAIRE,
                        # et `contribution_value` le prix du tarif, en unites de la
                        # monnaie (voir Membership.unite_de_la_contribution).
                        # / Paid in points: the membership says so; the value is in units.
                        if membership and _tarif_est_en_points(article_ad["price"]):
                            membership.payment_method = PaymentMethod.NON_MONETAIRE
                            membership.save(update_fields=["payment_method"])
                        if membership:
                            product_uuid_ad = str(article_ad["product"].uuid)
                            ligne_ad = lignes_par_product.get(product_uuid_ad)
                            if ligne_ad:
                                ligne_ad.membership = membership
                                ligne_ad.save(update_fields=["membership"])
                            _appliquer_les_effets_d_une_adhesion_vendue_en_caisse(
                                membership, ligne_ad
                            )

                # ----- 7f) Encaisser la vente, EN DERNIER -----
                # `encaisser_vente` vérifie les deux égalités et pose le numéro. Si elles
                # ne tiennent pas, il lève `EgaliteDeVenteRompue` : tout le bloc est
                # annulé (lignes, débits locaux, recharges, adhésions). Les lignes passent
                # ensuite en V et sortent leur stock (encaisser_et_valider).
                # / Settle the sale, LAST: a broken equality rolls back the whole block.
                #   Then the lines become VALID and take their stock out.
                if vente is not None:
                    _vente_encaissee, produits_stock_negatif = encaisser_et_valider(
                        vente
                    )

        except SoldeInsuffisant:
            # Race condition : solde a changé entre le check et le débit
            # / Race condition: balance changed between check and debit
            # INCIDENT rarissime : si le legacy a déjà été débité (hors atomic) et que l'atomic
            # local échoue ensuite, le FED/TLF fédéré est prélevé SANS LigneArticle. On le
            # JOURNALISE pour régularisation manuelle (le legacy n'est pas annulable automatiquement).
            # / Rare INCIDENT: legacy already debited but local atomic failed → log for manual fix.
            if message_d_incident_legacy:
                logger.error(
                    f"{message_d_incident_legacy} Solde local insuffisant dans l'atomic."
                )
            nom_monnaie_fallback = _("Monnaie locale")
            premier_asset_fallback = assets_accessibles.filter(
                category__in=[Asset.TLF, Asset.TNF, Asset.FED],
            ).first()
            if premier_asset_fallback:
                nom_monnaie_fallback = premier_asset_fallback.name

            donnees_paiement["missing"] = total_en_euros
            context_insuffisant = {
                "currency_data": CURRENCY_DATA,
                "payment": donnees_paiement,
                "card": {"name": carte_client.number},
                # Numero imprime (jamais le tag NFC) et soldes en pastilles
                # / Printed number (never the NFC tag) and balances as pills
                "carte_ref": carte_client.number,
                "soldes": _soldes_locaux_pour_affichage(wallet_client),
                "monnaie_name": nom_monnaie_fallback,
                "payments_accepted": {
                    "accepte_especes": point_de_vente.accepte_especes,
                    "accepte_carte_bancaire": point_de_vente.accepte_carte_bancaire,
                },
                "uuid_transaction": "",
            }
            # Panier en points (une seule monnaie, voir _monnaie_du_panier) : le
            # manque est dans cette monnaie, et aucun complement n'est propose.
            # / Points cart: shortfall in that currency, no complement offered.
            if articles_non_fiduciaires:
                monnaie_du_panier_en_points = articles_non_fiduciaires[0]["price"].asset
                context_insuffisant["nom_monnaie_du_panier_en_points"] = (
                    monnaie_du_panier_en_points.name
                )
            return render(
                request,
                "laboutik/partial/hx_funds_insufficient.html",
                context_insuffisant,
            )

        except EgaliteDeVenteRompue as erreur_d_egalite:
            # Les règlements ne couvrent pas exactement les articles : le bloc atomic a
            # tout annulé (lignes, débits locaux, recharges, adhésions). Le débit legacy,
            # fait avant, reste : même journal d'incident que pour un solde insuffisant.
            # La caisse montre son écran d'erreur, jamais une erreur 500.
            # / Broken equality: the atomic block rolled everything back. The legacy
            #   debit stays: same incident log. The register shows its error screen.
            if message_d_incident_legacy:
                logger.error(
                    f"{message_d_incident_legacy} Égalité de la vente rompue dans l'atomic."
                )
            logger.error(
                f"Vente NFC refusée (égalité rompue) — uuid_transaction={uuid_transaction} "
                f"carte={carte_courte(carte_client.tag_id)} : {erreur_d_egalite}"
            )
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _(
                    "Le paiement n'a pas été enregistré : la vente est incohérente. "
                    "Prévenez un responsable du lieu."
                ),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=409
            )

        except Exception as erreur_imprevue:
            # Toute AUTRE exception dans l'atomic (erreur du service, contrainte de la
            # base…) : le local est annulé, mais le débit du réseau, fait avant, reste
            # prélevé SANS vente ni ligne. On JOURNALISE l'incident avec le message
            # préparé avant l'atomic, plus l'exception, puis on relaie l'exception
            # (500 volontaire). Cet `except` vient APRÈS les deux autres : ils gardent
            # leur écran de la caisse.
            # / Any OTHER exception in the atomic: the network debit, done before, stays
            #   taken without a sale. Log the prepared incident message plus the
            #   exception, then re-raise (500). This `except` comes AFTER the other two.
            if message_d_incident_legacy:
                logger.error(
                    f"{message_d_incident_legacy} "
                    f"Exception imprévue dans l'atomic : {erreur_imprevue}"
                )
            raise

        # ================================================================ #
        #  PHASE 8 : Succès — soldes multi-asset                            #
        #  PHASE 8: Success — multi-asset balances                          #
        # ================================================================ #

        fed_avant_paiement_centimes, fed_disponible = _fed_avant_le_paiement(
            carte_client, adherent, depensable_legacy, legacy_disponible, montant_legacy
        )

        # Avant / apres de TOUS les assets débités (non-fiduciaires, cascade locale, FED)
        # et solde total de la carte.
        # / Before / after of ALL debited assets, and the card's total balance.
        carte_pour_le_succes = _carte_pour_l_ecran_de_succes(
            carte=carte_client,
            lignes_debitees=lignes_non_fidu + lignes_nfc,
            fed_avant_paiement_centimes=fed_avant_paiement_centimes,
            fed_disponible=fed_disponible,
            fed_debite_centimes=montant_legacy,
        )
        soldes_apres_paiement = carte_pour_le_succes["soldes"]

        # Regroupement par carte pour l'ecran de succes (un cadre par carte)
        # / Grouped per card for the success screen (one frame per card)
        cartes_apres_paiement = []
        if soldes_apres_paiement:
            cartes_apres_paiement.append(carte_pour_le_succes)

        # Pour la rétro-compatibilité du template, on passe aussi le solde
        # du 1er asset débité comme nouveau_solde et monnaie_name.
        # / For template backward compatibility, also pass the first
        # debited asset's balance as nouveau_solde and monnaie_name.
        nouveau_solde_euros = None
        nom_monnaie_principal = ""
        if soldes_apres_paiement:
            nouveau_solde_euros = soldes_apres_paiement[0]["solde_euros"]
            nom_monnaie_principal = soldes_apres_paiement[0]["name"]

        # Panier en points (une seule monnaie) : le total paye s'ecrit dans cette
        # monnaie. Vide pour un panier en euros.
        # / Points cart: the paid total is written in that currency.
        nom_monnaie_du_panier_en_points = ""
        if articles_non_fiduciaires:
            nom_monnaie_du_panier_en_points = articles_non_fiduciaires[0]["price"].asset.name

        context = {
            "currency_data": CURRENCY_DATA,
            "payment": donnees_paiement,
            "monnaie_name": nom_monnaie_principal,
            "moyen_paiement": PAYMENT_METHOD_TRANSLATIONS.get(moyen_paiement_code, ""),
            "deposit_is_present": consigne_dans_panier,
            "total": total_en_euros,
            "nom_monnaie_du_panier_en_points": nom_monnaie_du_panier_en_points,
            # Total du panier recalcule par le serveur, en centimes (ou centiemes
            # de points) : l'ecran l'affiche pour un panier en points.
            # / Server-computed cart total, in cents (or hundredths of points).
            "total_du_panier_centimes": total_centimes,
            "state": state,
            "original_payment": None,
            # Données spécifiques NFC / NFC-specific data
            "nouveau_solde": nouveau_solde_euros,
            "card_name": carte_client.tag_id,
            "uuid_transaction": str(uuid_transaction),
            "uuid_vente": _uuid_de_la_vente_du_paiement(uuid_transaction),
            "uuid_pv": str(point_de_vente.uuid),
            # Multi-asset : liste des soldes après paiement
            # / Multi-asset: list of balances after payment
            "soldes_apres_paiement": soldes_apres_paiement,
            "cartes_apres_paiement": cartes_apres_paiement,
            "produits_stock_negatif": produits_stock_negatif,
            # Avertissements du rattachement de carte (adhesion) : le caissier doit savoir
            # qu'une carte n'a pas ete rattachee, meme si la vente a abouti.
            # / Card-linking warnings: the cashier must know a card was not attached.
            "avertissements_adhesion": adherent["avertissements"] if adherent else [],
            # Adhesions actives du titulaire, seulement si le reglage laboutik
            # l'autorise (liste vide sinon).
            # / Holder's active memberships, only if the laboutik setting allows it.
            "adhesions_actives": _adhesions_a_afficher_apres_paiement(carte_client),
        }

        return render(
            request, "laboutik/partial/hx_return_payment_success.html", context
        )

    # ----------------------------------------------------------------------- #
    #  Flow identification client : identification obligatoire avant paiement  #
    #  Client identification flow: mandatory identification before payment     #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["get"],
        url_path="lire_nfc_client",
        url_name="lire_nfc_client",
    )
    def lire_nfc_client(self, request):
        """
        GET /laboutik/paiement/lire_nfc_client/
        Attente NFC pour identification client. Apres scan, POST vers identifier_client.
        / NFC read wait for client identification. After scan, POST to identifier_client.

        LOCALISATION : laboutik/views.py

        Les flags du panier (panier_a_recharges, panier_a_adhesions, moyens_paiement)
        sont propages via query params depuis hx_display_type_payment.html.
        / Cart flags are propagated via query params from hx_display_type_payment.html.
        """
        panier_a_recharges = request.GET.get("panier_a_recharges", "")
        panier_a_adhesions = request.GET.get("panier_a_adhesions", "")
        panier_a_billets = request.GET.get("panier_a_billets", "")
        moyens_paiement_csv = request.GET.get("moyens_paiement", "")
        context = {
            "panier_a_recharges": panier_a_recharges,
            "panier_a_adhesions": panier_a_adhesions,
            "panier_a_billets": panier_a_billets,
            "moyens_paiement_csv": moyens_paiement_csv,
        }
        return render(request, "laboutik/partial/hx_lire_nfc_client.html", context)

    @action(
        detail=False,
        methods=["get"],
        url_path="formulaire_identification_client",
        url_name="formulaire_identification_client",
    )
    def formulaire_identification_client(self, request):
        """
        GET /laboutik/paiement/formulaire_identification_client/
        Affiche le formulaire email/nom/prenom vierge pour identifier le client.
        / Displays the blank email/name form for client identification.

        LOCALISATION : laboutik/views.py

        Les flags du panier sont propages via query params.
        / Cart flags are propagated via query params.
        """
        panier_a_recharges = request.GET.get("panier_a_recharges", "")
        panier_a_adhesions = request.GET.get("panier_a_adhesions", "")
        panier_a_billets = request.GET.get("panier_a_billets", "")
        moyens_paiement_csv = request.GET.get("moyens_paiement", "")
        context = {
            "panier_a_recharges": panier_a_recharges,
            "panier_a_adhesions": panier_a_adhesions,
            "panier_a_billets": panier_a_billets,
            "moyens_paiement_csv": moyens_paiement_csv,
            **_contexte_newsletter_du_lieu(panier_a_adhesions == "True"),
        }
        return render(
            request,
            "laboutik/partial/hx_formulaire_identification_client.html",
            context,
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="identifier_client",
        url_name="identifier_client",
    )
    def identifier_client(self, request):
        """
        POST /laboutik/paiement/identifier_client/

        Recoit tag_id (scan NFC) OU email/nom/prenom (formulaire).
        Le POST contient aussi les repid-* (articles du panier) et uuid_pv,
        car le formulaire soumis est #addition-form (qui contient tout).

        Retourne :
        - Si user identifie → hx_display_type_payment.html, mode client_identifie
          (resume articles + tuiles de paiement)
        - Si carte anonyme → hx_formulaire_identification_client.html (pre-rempli avec tag_id)
        - Si formulaire soumis avec email → validation puis meme popup (client_identifie)

        Receives tag_id (NFC scan) OR email/name (form).
        POST also contains repid-* (cart articles) and uuid_pv,
        because the submitted form is #addition-form (which contains everything).

        Returns:
        - If user identified → hx_display_type_payment.html in client_identifie mode
        - If anonymous card → hx_formulaire_identification_client.html (pre-filled with tag_id)
        - If form submitted with email → validation then the same popup

        LOCALISATION : laboutik/views.py
        """
        tag_id = request.POST.get("tag_id", "").upper().strip()
        email = request.POST.get("email_adhesion", "").strip().lower()
        prenom = request.POST.get("prenom_adhesion", "").strip()
        nom = request.POST.get("nom_adhesion", "").strip()

        # Flags du panier propages depuis les templates precedents (champs hidden)
        # / Cart flags propagated from previous templates (hidden fields)
        panier_a_recharges = request.POST.get("panier_a_recharges", "") == "True"
        panier_a_adhesions = request.POST.get("panier_a_adhesions", "") == "True"
        panier_a_billets = request.POST.get("panier_a_billets", "") == "True"
        moyens_paiement_csv = request.POST.get("moyens_paiement", "")
        moyens_paiement = [
            m.strip() for m in moyens_paiement_csv.split(",") if m.strip()
        ]

        # --- Reconstruire le panier depuis les repid-* du POST ---
        # Le #addition-form contient les articles (repid-*) et le PV (uuid_pv).
        # On les extrait pour afficher le recapitulatif article par article.
        # / Rebuild the cart from repid-* in POST data.
        # #addition-form contains articles (repid-*) and PV (uuid_pv).
        # We extract them to display the per-article recap.
        articles_panier = []
        total_en_euros = 0
        total_centimes = 0
        point_de_vente = None
        zone_de_recharge_permise = False
        reaffichage_apres_un_appui = False
        uuid_pv = request.POST.get("uuid_pv")
        if uuid_pv:
            try:
                point_de_vente = PointDeVente.objects.get(uuid=uuid_pv)
                recharge_permise = _le_responsable_peut_recharger(request)
                articles_panier = _articles_du_panier_et_de_l_addition(
                    request.POST,
                    point_de_vente,
                    recharge_permise=recharge_permise,
                )

                # Zone « Ajouter une recharge » : ses conditions se testent sur le
                # panier RECU. Un appui (« +5 » ou « Retirer ») modifie une copie
                # du POST, puis le panier est extrait a nouveau.
                # / "Add a top-up" zone: conditions tested on the RECEIVED cart. A tap
                #   edits a POST copy, then the cart is extracted again.
                zone_de_recharge_permise = _la_zone_de_recharge_du_client_est_permise(
                    request,
                    point_de_vente,
                    articles_panier,
                    tag_id,
                    panier_a_recharges,
                )
                # L'appui est valide par un serializer. Un appui invalide (valeur
                # forgee, recharge offerte, tarif libre) est ignore : la popup est
                # reaffichee sans nouvelle ligne.
                # / The tap is validated by a serializer. An invalid tap is ignored.
                recharge_choisie = None
                retirer_les_recharges = False
                produits_de_recharge_payante = []
                if zone_de_recharge_permise:
                    produits_de_recharge_payante = _produits_de_recharge_payante_du_lieu()
                    serializer_de_l_appui = AppuiZoneRechargeClientSerializer(
                        data=request.POST,
                        context={"produits_de_recharge_payante": produits_de_recharge_payante},
                    )
                    if serializer_de_l_appui.is_valid():
                        recharge_choisie = serializer_de_l_appui.validated_data.get(
                            "recharge_du_client"
                        )
                        retirer_les_recharges = serializer_de_l_appui.validated_data.get(
                            "retirer_les_recharges_du_client", False
                        )
                if recharge_choisie is not None or retirer_les_recharges:
                    reaffichage_apres_un_appui = True
                    donnees_du_panier = request.POST.copy()
                    _appliquer_l_appui_de_la_zone_de_recharge(
                        donnees_du_panier,
                        recharge_choisie,
                        retirer_les_recharges,
                        produits_de_recharge_payante,
                    )
                    articles_panier = _articles_du_panier_et_de_l_addition(
                        donnees_du_panier,
                        point_de_vente,
                        recharge_permise=recharge_permise,
                    )

                total_centimes = _calculer_total_panier_centimes(articles_panier)
                total_en_euros = total_centimes / 100
            except (PointDeVente.DoesNotExist, ValueError):
                pass

        user = None
        carte = None

        # Option 1 : scan NFC — chercher la carte et son user
        # / Option 1: NFC scan — find the card and its user
        if tag_id:
            try:
                carte = trouver_ou_rapatrier_la_carte(tag_id)
                user = carte.user
            except CarteCashless.DoesNotExist:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _("Carte inconnue"),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request, "laboutik/partial/hx_messages.html", context_erreur
                )
            except (FedowInjoignable, CarteDUnLieuNonMigre) as refus_de_la_carte:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": refus_de_la_carte.message_pour_l_ecran,
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request, "laboutik/partial/hx_messages.html", context_erreur
                )

        # Option 2 : formulaire email — valider avec le serializer
        # / Option 2: email form — validate with serializer
        if email and not user:
            serializer = ClientIdentificationSerializer(data=request.POST)
            if not serializer.is_valid():
                # Premiere erreur trouvee pour l'affichage
                # / First error found for display
                premiere_erreur = ""
                for champ, erreurs in serializer.errors.items():
                    premiere_erreur = erreurs[0]
                    break
                context = {
                    "tag_id": tag_id,
                    "email": email,
                    "prenom": prenom,
                    "nom": nom,
                    "erreur": premiere_erreur,
                    # Garde la case newsletter cochee si le formulaire revient en erreur
                    # / Keep the newsletter box ticked if the form comes back with an error
                    "newsletter_cochee": request.POST.get("newsletter_adhesion", ""),
                    "panier_a_recharges": panier_a_recharges,
                    "panier_a_adhesions": panier_a_adhesions,
                    "panier_a_billets": panier_a_billets,
                    "moyens_paiement_csv": moyens_paiement_csv,
                    **_contexte_newsletter_du_lieu(panier_a_adhesions),
                }
                return render(
                    request,
                    "laboutik/partial/hx_formulaire_identification_client.html",
                    context,
                )

            email = serializer.validated_data["email_adhesion"]
            prenom = serializer.validated_data["prenom_adhesion"]
            nom = serializer.validated_data["nom_adhesion"]

            user = get_or_create_user(email, send_mail=False)
            # Mettre a jour prenom/nom si pas deja renseignes
            # / Update first/last name if not already set
            nom_ou_prenom_modifie = False
            if prenom and not user.first_name:
                user.first_name = prenom
                nom_ou_prenom_modifie = True
            if nom and not user.last_name:
                user.last_name = nom
                nom_ou_prenom_modifie = True
            if nom_ou_prenom_modifie:
                user.save(update_fields=["first_name", "last_name"])

        # ------------------------------------------------------------------
        # COURT-CIRCUIT : panier avec UNIQUEMENT des recharges gratuites (RC/TM)
        # et une carte scannee (user ou anonyme).
        # Pas de paiement necessaire → on credite immediatement et on affiche le succes.
        # Les RC/TM sont des cadeaux : le caissier scanne la carte et c'est tout.
        #
        # SHORT-CIRCUIT: cart with ONLY free top-ups (RC/TM) and a scanned card.
        # No payment needed → credit immediately and show success.
        # RC/TM are gifts: the cashier scans the card and that's it.
        # ------------------------------------------------------------------
        panier_uniquement_gratuit = _panier_contient_uniquement_recharges_gratuites(
            articles_panier
        )
        if carte and panier_uniquement_gratuit:
            ip_client = request.META.get("REMOTE_ADDR", "0.0.0.0")
            wallet_client = _obtenir_ou_creer_wallet(carte)

            with db_transaction.atomic():
                # Une vente ordinaire, sans règlement d'argent : la recharge cadeau est
                # un article hors chiffre d'affaires, entièrement offert, et le service
                # de vente lui écrit un règlement « offert » (FREE). Ce parcours n'a pas
                # de clé d'idempotence (pas d'écran de paiement) : la vente n'en a pas.
                # / An ordinary sale with no money: the gift top-up is fully offered,
                #   the service writes a FREE payment. No idempotency key on this path.
                vente_de_la_recharge_cadeau = ouvrir_vente(
                    origine=SaleOrigin.LABOUTIK,
                    nature=Vente.Nature.VENTE,
                    point_de_vente=point_de_vente,
                    operateur=_operateur_de_la_caisse(request),
                    client=carte.user,
                    carte=carte,
                )
                _executer_recharges(
                    articles_panier,
                    wallet_client,
                    carte,
                    code_methode_paiement="gift",
                    ip_client=ip_client,
                    point_de_vente=point_de_vente,
                    vente=vente_de_la_recharge_cadeau,
                )
                encaisser_et_valider(vente_de_la_recharge_cadeau)

            # Construire le recapitulatif des articles credites
            # / Build the recap of credited items
            carte_label = carte.tag_id
            if user:
                carte_label = user.first_name or carte.tag_id
            articles_pour_recapitulatif = _construire_recapitulatif_articles(
                articles_panier,
                carte_label,
                "",
            )

            # Construire donnees_paiement minimal pour le template de succes
            # / Build minimal payment data for the success template
            donnees_paiement = {
                "total": total_en_euros * 100,
                "give_back": 0,
                "uuid_transaction": "",
            }
            state = request.POST.get("stateJson", "{}")
            context = {
                "currency_data": CURRENCY_DATA,
                "payment": donnees_paiement,
                "moyen_paiement": _("crédit offert"),
                "total": total_en_euros,
                "state": state,
                "deposit_is_present": False,
                "original_payment": None,
                "uuid_transaction": "",
                "uuid_pv": uuid_pv or "",
                "articles_pour_recapitulatif": articles_pour_recapitulatif,
            }
            return render(
                request, "laboutik/partial/hx_return_payment_success.html", context
            )

        # Donnees de la zone « Ajouter une recharge », ou None si elle est cachee.
        # / "Add a top-up" zone data, or None when hidden.
        zone_de_recharge_du_client = None
        if zone_de_recharge_permise:
            zone_de_recharge_du_client = _contexte_de_la_zone_de_recharge_du_client(
                articles_panier, reaffichage_apres_un_appui
            )

        # User identifie → ecran recapitulatif avec articles et boutons de paiement
        # / User identified → recap screen with articles and payment buttons
        if user:
            # Le solde affiche est celui de la CARTE scannee : monnaies locales + argent
            # du reseau (ancien Fedow), comme le « check carte ». Le paiement NFC depense
            # les deux : n'afficher que le local montrerait 0 € a une carte qui peut payer.
            # Sans carte (client identifie par e-mail), l'ecran n'affiche pas de solde.
            # / The shown balance is the scanned CARD's: local + network money, like the
            #   card check. Without a card, the screen shows no balance.
            solde = 0
            if carte is not None:
                solde_complet_de_la_carte = obtenir_solde_complet_carte(carte)
                solde = solde_complet_de_la_carte["total_centimes"] / 100

            user_prenom = user.first_name or prenom
            user_nom = user.last_name or nom

            return _rendre_popup_paiement_client_identifie(
                request,
                point_de_vente=point_de_vente,
                articles_panier=articles_panier,
                total_centimes=total_centimes,
                moyens_paiement_du_post=moyens_paiement,
                client_email=user.email,
                client_prenom=user_prenom,
                client_nom=user_nom,
                client_solde=solde,
                tag_id=tag_id,
                panier_a_recharges=panier_a_recharges,
                panier_a_adhesions=panier_a_adhesions,
                panier_a_billets=panier_a_billets,
                zone_de_recharge_du_client=zone_de_recharge_du_client,
            )

        # ------------------------------------------------------------------
        # Carte anonyme (scan NFC, pas de user associe a la carte).
        # Anonymous card (NFC scan, no user linked to the card).
        #
        # QUAND LE FORMULAIRE EMAIL/NOM/PRENOM S'AFFICHE :
        # Le formulaire ne s'affiche que si le panier contient un article
        # qui NECESSITE un user en base de donnees :
        #   - Adhesion (AD) → cree un Membership lie a un user
        #   - Billet → cree une Reservation liee a un user
        #
        # QUAND LE FORMULAIRE NE S'AFFICHE PAS :
        # Si le panier ne contient QUE des recharges (RE/RC/TM), le user
        # n'est pas necessaire. La recharge credite le wallet de la carte
        # (wallet_ephemere pour les cartes anonymes, cree automatiquement).
        # On passe directement au recapitulatif avec les boutons de paiement.
        #
        # WHEN THE EMAIL/NAME FORM IS SHOWN:
        # Only when the cart contains an item that REQUIRES a user in DB:
        #   - Membership (AD) → creates a Membership linked to a user
        #   - Ticket → creates a Reservation linked to a user
        #
        # WHEN THE FORM IS SKIPPED:
        # If the cart contains ONLY top-ups (RE/RC/TM), no user is needed.
        # The top-up credits the card's wallet (wallet_ephemere for anonymous
        # cards, auto-created). We go straight to recap with payment buttons.
        # ------------------------------------------------------------------
        if carte and not user:
            panier_necessite_un_user = panier_a_adhesions or panier_a_billets

            if panier_necessite_un_user:
                # Adhesion ou billet dans le panier → il faut identifier le client
                # / Membership or ticket in cart → client identification required
                context = {
                    "tag_id": tag_id,
                    "panier_a_recharges": panier_a_recharges,
                    "panier_a_adhesions": panier_a_adhesions,
                    "panier_a_billets": panier_a_billets,
                    "moyens_paiement_csv": moyens_paiement_csv,
                    **_contexte_newsletter_du_lieu(panier_a_adhesions),
                }
                return render(
                    request,
                    "laboutik/partial/hx_formulaire_identification_client.html",
                    context,
                )

            # Recharge seule sur carte anonyme → pas besoin de user.
            # On affiche le recapitulatif directement avec le tag_id de la carte.
            # Le solde affiche est complet : monnaies locales + argent du reseau
            # (ancien Fedow), comme le « check carte ». La lecture cree le wallet
            # ephemere de la carte s'il n'existe pas encore.
            # / Top-up only on anonymous card → no user needed.
            # Show recap directly with the card's tag_id, with the full balance
            # (local + network money); the read creates the ephemeral wallet if needed.
            solde_complet_de_la_carte = obtenir_solde_complet_carte(carte)
            solde_carte = solde_complet_de_la_carte["total_centimes"] / 100

            # Le recapitulatif nomme la carte par son tag_id (pas de nom de client).
            # / The recap names the card by its tag_id (no client name).
            return _rendre_popup_paiement_client_identifie(
                request,
                point_de_vente=point_de_vente,
                articles_panier=articles_panier,
                total_centimes=total_centimes,
                moyens_paiement_du_post=moyens_paiement,
                client_email="",
                client_prenom=_("Carte anonyme"),
                client_nom=carte.number,
                client_solde=solde_carte,
                tag_id=tag_id,
                panier_a_recharges=panier_a_recharges,
                panier_a_adhesions=panier_a_adhesions,
                panier_a_billets=panier_a_billets,
                zone_de_recharge_du_client=zone_de_recharge_du_client,
            )

        # Aucune info → formulaire vierge
        # / No info → blank form
        context = {
            "panier_a_recharges": panier_a_recharges,
            "panier_a_adhesions": panier_a_adhesions,
            "panier_a_billets": panier_a_billets,
            "moyens_paiement_csv": moyens_paiement_csv,
            **_contexte_newsletter_du_lieu(panier_a_adhesions),
        }
        return render(
            request,
            "laboutik/partial/hx_formulaire_identification_client.html",
            context,
        )

    # ----------------------------------------------------------------------- #
    #  Annexes : lecture et vérification de carte NFC                           #
    #  Utilities: NFC card reading and checking                                #
    # ----------------------------------------------------------------------- #

    @action(detail=False, methods=["get"], url_path="lire_nfc", url_name="lire_nfc")
    def lire_nfc(self, request):
        """
        GET /laboutik/paiement/lire_nfc/?total=12.5&devise=€
        Affiche la popup « Approchez la carte » d'un paiement cashless, avec le total.
        / Displays the "Tap the card" popup of a cashless payment, with the total.

        LOCALISATION : laboutik/views.py

        FLUX :
        1. Clic sur une tuile CASHLESS (_tuiles_paiement.html,
           hx_display_type_payment.html, hx_funds_insufficient.html).
        2. La tuile envoie le total et son unite dans l'URL.
        3. Cette vue rend hx_read_nfc.html, qui affiche le total.
        4. La lecture de la carte soumet #addition-form vers payer().

        Le total sert seulement a l'affichage. payer() recalcule toujours le
        montant depuis le panier : on ne fait jamais confiance a ce parametre.
        Sans total (ou total illisible), la popup s'affiche sans montant.
        / Display only: payer() always recomputes the amount from the cart.
        """
        # Le parametre GET peut contenir une virgule (locale francaise).
        # / The GET param may contain a comma (French locale).
        total_brut = request.GET.get("total", "")
        total_brut = total_brut.replace(",", ".")
        try:
            total_a_payer = float(total_brut)
        except (ValueError, TypeError):
            total_a_payer = None

        # Unite du total : l'euro, ou le nom d'une monnaie de points.
        # / Unit of the total: euro, or a points currency name.
        symbole_de_la_devise = request.GET.get("devise") or CURRENCY_DATA["symbol"]

        context = {
            "total": total_a_payer,
            "currency_data": {"symbol": symbole_de_la_devise},
        }
        return render(request, "laboutik/partial/hx_read_nfc.html", context)

    # ----------------------------------------------------------------------- #
    #  Paiement complémentaire NFC (espèces, CB, ou 2ème carte)                #
    #  NFC complement payment (cash, CC, or 2nd card)                          #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["post"],
        url_path="lire_nfc_complement",
        url_name="lire_nfc_complement",
    )
    def lire_nfc_complement(self, request):
        """
        POST /laboutik/paiement/lire_nfc_complement/
        Affiche l'écran d'attente NFC pour la 2ème carte (complément).
        Les données de la carte 1 (tag, cascade, total) arrivent dans le corps du
        POST, depuis les champs cachés de #complement-form (hx_complement_paiement.html).
        POST et non GET : le tag de la carte du client ne doit jamais passer dans une
        URL (journaux d'accès du serveur et du proxy).
        / Displays the NFC wait screen for the 2nd card (complement). Card 1 data
          comes in the POST body. POST, not GET: the card tag must never be in a URL.

        LOCALISATION : laboutik/views.py
        """
        tag_id_carte1 = request.POST.get("tag_id_carte1", "")
        cascade_carte1_json = request.POST.get("cascade_carte1", "[]")
        total_nfc_carte1 = request.POST.get("total_nfc_carte1", "0")

        context = {
            "tag_id_carte1": tag_id_carte1,
            "cascade_carte1_json": cascade_carte1_json,
            "total_nfc_carte1": total_nfc_carte1,
        }
        return render(
            request,
            "laboutik/partial/hx_lire_nfc_complement.html",
            context,
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="payer_complementaire",
        url_name="payer_complementaire",
    )
    def payer_complementaire(self, request):
        """
        POST /laboutik/paiement/payer_complementaire/
        Protege le paiement complementaire contre un double envoi, puis l'execute.
        / Guards the complementary payment against a double submit, then runs it.

        LOCALISATION : laboutik/views.py

        Meme cle d'idempotence que payer() : complement-form inclut #addition-form.
        Le 1er passage « 2e carte insuffisante » n'ecrit rien en base : le 2e
        passage peut donc reutiliser la meme cle sans etre pris pour un doublon.
        / Same idempotency key as payer(). The "2nd card insufficient" first pass
        writes nothing, so the second pass can reuse the key.
        """
        # Paiement PUIS cloture de l'addition, sous le meme verrou d'idempotence.
        # / Payment THEN bill closure, under the same idempotency lock.
        def payer_puis_cloturer_l_addition(request, uuid_transaction_impose=None):
            reponse_du_paiement = self._executer_paiement_complementaire(
                request, uuid_transaction_impose=uuid_transaction_impose
            )
            return _cloturer_l_addition_payee(
                request, reponse_du_paiement, cle_du_paiement=uuid_transaction_impose
            )

        try:
            return _executer_avec_cle_idempotence(
                request,
                payer_puis_cloturer_l_addition,
            )
        except AdditionDejaReglee:
            return _reponse_table_deja_encaissee(request)
        except AdditionModifiee:
            return _reponse_addition_modifiee(request)
        except EgaliteDeVenteRompue as erreur_d_egalite:
            # Filet : les flux du complement l'attrapent deja en interne.
            # / Safety net: the complement flows already catch it internally.
            return _reponse_vente_incoherente(request, erreur_d_egalite)

    def _executer_paiement_complementaire(self, request, uuid_transaction_impose=None):
        """
        Finalise un paiement NFC avec complément (espèces, CB, ou 2ème carte).
        / Finalizes an NFC payment with complement (cash, CC, or 2nd card).

        LOCALISATION : laboutik/views.py

        Flux / Flow:
        1. Relire les articles du panier depuis les repid-* du POST
        2. Relire tag_id_carte1, cascade_carte1 (JSON), total_nfc_carte1
        3. Relire moyen_complement (espece, carte_bancaire, ou nfc)
        4. Retrouver la carte1 et son wallet
        5. RE-CALCULER la cascade (protection race condition)
        6. Si espèces ou CB → bloc atomic (débits NFC + lignes espèces/CB)
        7. Si NFC → cascade sur la 2ème carte, si insuffisant → re-render
        8. Succès → render hx_return_payment_success.html
        """

        import json as json_module
        from collections import OrderedDict

        # ---------------------------------------------------------- #
        # 1. Relire le point de vente et les articles du panier
        # / 1. Re-read the POS and cart articles
        # ---------------------------------------------------------- #
        donnees_paiement = request.POST.dict()
        uuid_pv = donnees_paiement.get("uuid_pv")
        try:
            point_de_vente = PointDeVente.objects.get(uuid=uuid_pv)
        except (PointDeVente.DoesNotExist, ValueError):
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _("Point de vente introuvable"),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=404
            )

        # Un complement suit toujours un paiement par carte cashless (carte 1) : memes
        # regles que le cashless pour une addition de table (pas d'article en points).
        # / A complement follows a cashless payment: same rules as cashless for a bill.
        refus_du_moyen = _refus_si_moyen_interdit_pour_une_table(request, "nfc")
        if refus_du_moyen is not None:
            return refus_du_moyen

        # Avec une table : le panier + l'addition de la table.
        # / With a table: the cart + the table bill.
        try:
            articles_panier = _articles_du_panier_et_de_l_addition(
                request.POST,
                point_de_vente,
                recharge_permise=_le_responsable_peut_recharger(request),
            )
        except ValueError as e:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": str(e),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # Table : tout est envoye, et le total est celui annonce.
        # / Table: everything was sent, and the total is the announced one.
        refus_des_articles_a_envoyer = _refus_si_des_articles_restent_a_envoyer(
            request, articles_panier, point_de_vente
        )
        if refus_des_articles_a_envoyer is not None:
            return refus_des_articles_a_envoyer
        refus_de_l_addition_changee = _refus_si_l_addition_a_change(
            request, articles_panier
        )
        if refus_de_l_addition_changee is not None:
            return refus_de_l_addition_changee

        # Un panier en points ou en temps ne se complete jamais : il se paie avec
        # une seule carte (le popup « solde insuffisant » ne propose pas de
        # complement). Cette garde refuse un POST direct.
        # / A points or time cart is never completed: refuses a direct POST.
        if _panier_est_en_points(articles_panier):
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _(
                    "Un panier en points ou en temps se paie uniquement avec la "
                    "carte du client."
                ),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        # Une recharge cadeau se fait à part : même garde que `_executer_paiement`,
        # pour un POST qui arriverait directement ici. Avant tout débit.
        # / A gift top-up is done on its own: same guard as _executer_paiement.
        if _panier_melange_recharge_cadeau_et_autres_articles(articles_panier):
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _(
                    "La recharge cadeau se fait à part : retirez les autres articles."
                ),
                "selector_bt_retour": "#messages",
            }
            return render(
                request, "laboutik/partial/hx_messages.html", context_erreur, status=400
            )

        total_centimes = _calculer_total_panier_centimes(articles_panier)
        state = _construire_state(point_de_vente, user=request.user)

        # ---------------------------------------------------------- #
        # 2. Relire les données cascade de la carte1
        # / 2. Re-read card1 cascade data
        # ---------------------------------------------------------- #
        tag_id_carte1 = request.POST.get("tag_id_carte1", "").upper().strip()
        moyen_complement = request.POST.get("moyen_complement", "")

        # ---------------------------------------------------------- #
        # 3. Retrouver la carte1 et son wallet
        # / 3. Find card1 and its wallet
        # ---------------------------------------------------------- #
        try:
            carte1 = trouver_ou_rapatrier_la_carte(tag_id_carte1)
        except CarteCashless.DoesNotExist:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": _("Carte 1 inconnue"),
                "selector_bt_retour": "#messages",
            }
            return render(request, "laboutik/partial/hx_messages.html", context_erreur)
        except (FedowInjoignable, CarteDUnLieuNonMigre) as refus_de_la_carte:
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "warning",
                "msg_content": refus_de_la_carte.message_pour_l_ecran,
                "selector_bt_retour": "#messages",
            }
            return render(request, "laboutik/partial/hx_messages.html", context_erreur)

        wallet_carte1 = _obtenir_ou_creer_wallet(carte1)
        tenant_courant = connection.tenant

        # ---------------------------------------------------------- #
        # 4. RE-CALCULER la cascade sur la carte1 (race condition)
        # / 4. RE-CALCULATE cascade on card1 (race condition protection)
        # ---------------------------------------------------------- #
        assets_accessibles = AssetService.obtenir_assets_accessibles(tenant_courant)

        soldes_cascade_carte1 = _soldes_de_la_cascade_fiduciaire(
            wallet_carte1, assets_accessibles
        )

        # Classifier les articles (même logique que _payer_par_nfc Phase 2)
        # / Classify articles (same logic as _payer_par_nfc Phase 2)
        articles_fiduciaires = []
        articles_adhesion = []
        articles_recharge_gratuite = []
        articles_non_fiduciaires = []

        for article in articles_panier:
            produit = article["product"]
            prix_obj = article["price"]
            methode = produit.methode_caisse

            # Aucun tarif en points n'arrive ici : la garde en tete de cette
            # fonction refuse un panier en points. Si elle etait retiree, ce
            # classement (adhesion d'abord) debiterait en euros une adhesion en
            # points : reprendre alors celui de _payer_par_nfc (phase 2).
            # / No points price reaches this point (guard at the top). Without
            #   that guard, this order would debit a points membership in euros.
            if produit.categorie_article == Product.ADHESION:
                articles_adhesion.append(article)
            elif methode in METHODES_RECHARGE_GRATUITES:
                articles_recharge_gratuite.append(article)
            elif (
                getattr(prix_obj, "non_fiduciaire", False)
                and prix_obj.asset is not None
            ):
                articles_non_fiduciaires.append(article)
            else:
                articles_fiduciaires.append(article)

        articles_pour_cascade = articles_fiduciaires + articles_adhesion

        # GARDE ADHESION, AVANT TOUT DEBIT : une carte anonyme n'a pas de titulaire,
        # l'adherent est donc celui de l'e-mail saisi au comptoir. Sa declaration au
        # reseau attend la derniere seconde avant le bloc atomic.
        # La carte de l'adherent est la carte 1 : `tag_id` porte la 2e carte.
        # / MEMBERSHIP GUARD, BEFORE ANY DEBIT: an anonymous card has no owner, the
        #   member is the typed email. The member's card is card 1: `tag_id` is card 2.
        adherent_identifie = None
        if articles_adhesion and carte1.user is None:
            try:
                adherent_identifie = _identifier_adherent(
                    request, articles_panier, tag_id_de_la_carte=tag_id_carte1
                )
            except ValueError as erreur_adherent:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": f"{erreur_adherent}",
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request,
                    "laboutik/partial/hx_messages.html",
                    context_erreur,
                    status=400,
                )

        # Cascade carte1 (recalcul)
        # / Card1 cascade (recalculation)
        lignes_nfc_carte1 = []
        soldes_restants_c1 = OrderedDict()
        for asset_c, solde_c in soldes_cascade_carte1.items():
            soldes_restants_c1[asset_c] = solde_c

        assets_debites = set()

        for article_cascade in articles_pour_cascade:
            montant_total_article = (
                article_cascade["prix_centimes"] * article_cascade["quantite"]
            )
            reste_article = montant_total_article

            for asset_courant, solde_courant in soldes_restants_c1.items():
                if reste_article <= 0:
                    break
                if solde_courant <= 0:
                    continue

                debit_sur_cet_asset = min(solde_courant, reste_article)
                payment_method_pour_asset = MAPPING_ASSET_CATEGORY_PAYMENT_METHOD[
                    asset_courant.category
                ]
                lignes_nfc_carte1.append(
                    (
                        article_cascade,
                        asset_courant,
                        debit_sur_cet_asset,
                        payment_method_pour_asset,
                    )
                )
                soldes_restants_c1[asset_courant] -= debit_sur_cet_asset
                reste_article -= debit_sur_cet_asset
                assets_debites.add(asset_courant)

            if reste_article > 0:
                lignes_nfc_carte1.append((article_cascade, None, reste_article, None))

        # Calculer le total complémentaire restant
        # / Calculate remaining complement total
        total_complementaire = 0
        for _art, asset_ligne, amount_ligne, _pm in lignes_nfc_carte1:
            if asset_ligne is None:
                total_complementaire += amount_ligne

        if total_complementaire <= 0:
            # Race condition heureuse : entre-temps le client a assez
            # → payer normalement (rediriger vers payer avec moyen_paiement=nfc)
            # / Happy race condition: client now has enough → pay normally
            context_erreur = {
                "action": "initUrlAddition();",
                "msg_type": "info",
                "msg_content": _(
                    "Le solde a changé, le paiement complet est possible. Réessayez."
                ),
                "selector_bt_retour": "#messages",
            }
            return render(request, "laboutik/partial/hx_messages.html", context_erreur)

        # ---------------------------------------------------------- #
        # 5. Aiguillage selon le moyen de complément
        # / 5. Route based on complement method
        # ---------------------------------------------------------- #

        ip_client = request.META.get("REMOTE_ADDR", "0.0.0.0")
        # Cle d'idempotence de payer() si fournie / idempotency key when provided
        uuid_transaction = uuid_transaction_impose or uuid_module.uuid4()

        donnees_paiement["total"] = total_centimes
        donnees_paiement["missing"] = 0
        donnees_paiement["give_back"] = 0

        # Somme donnee en centimes : saisie au pave especes (hx_confirm_payment.html).
        # Vide = compte juste.
        # / Given sum in cents, typed on the cash keypad. Empty = exact amount.
        somme_donnee_brute = donnees_paiement.get("given_sum", "")
        # Le JS envoie « somme x 100 » : ca peut donner 329.99999999999994.
        # On arrondit au centime au lieu d'un int() qui planterait.
        # / JS sends "sum x 100", which may be a float: round to the cent.
        donnees_paiement["given_sum"] = 0
        if somme_donnee_brute != "" and moyen_complement == "espece":
            try:
                donnees_paiement["given_sum"] = round(float(somme_donnee_brute))
            except ValueError:
                donnees_paiement["given_sum"] = 0

        # Reste apres une 2e carte, regle en especes ou en CB.
        # L'ecran « reste a payer » du 2e passage (2e carte insuffisante) renvoie
        # tag_id_carte2. On repart alors dans la branche 2e carte : elle recalcule
        # et debite les DEUX cartes, puis regle le reste avec le moyen choisi.
        # Sans ce routage, la branche especes/CB ne voyait que la carte 1 :
        # le reste attendu etait faux (especes refusees) et la carte 2 n'etait
        # jamais debitee (CB).
        # / Remainder after a 2nd card, paid in cash or CC: route to the 2nd-card
        #   branch, which debits BOTH cards, then settles the rest with this method.
        tag_id_carte2_du_complement = (
            request.POST.get("tag_id_carte2", "").upper().strip()
        )
        moyen_reste_apres_carte2 = ""
        reste_apres_carte2_en_especes_ou_cb = (
            moyen_complement in ("espece", "carte_bancaire")
            and tag_id_carte2_du_complement != ""
        )
        if reste_apres_carte2_en_especes_ou_cb:
            moyen_reste_apres_carte2 = moyen_complement
            moyen_complement = "nfc"

        if moyen_complement in ("espece", "carte_bancaire"):
            # ---------------------------------------------------------- #
            # 6. Complément espèces ou CB
            # / 6. Cash or CC complement
            # ---------------------------------------------------------- #
            # Déterminer le PaymentMethod pour le complément
            # / Determine PaymentMethod for the complement
            if moyen_complement == "espece":
                pm_complement = PaymentMethod.CASH
            else:
                pm_complement = PaymentMethod.CC

            # ===== CRAN LEGACY (C2.3) : le FED couvre une partie du reste, le solde en espèces/CB =====
            # On re-lit le FED FRAIS (anti-race), il couvre ce qu'il peut du reste. Débit HORS atomic
            # (appel réseau). Échec → fail-fast : rescan (aucun débit local). Le solde restant sera
            # réglé par le moyen complémentaire choisi (espèces/CB).
            # / LEGACY tier (C2.3): fresh FED read; cover what it can; debit OUTSIDE atomic; the
            # remaining balance is settled by the chosen complement method (cash/CC).
            lignes_legacy = []
            transactions_legacy = []
            montant_legacy = 0
            lignes_locales_c1 = [t for t in lignes_nfc_carte1 if t[1] is not None]
            lignes_complement_c1 = [t for t in lignes_nfc_carte1 if t[1] is None]
            depensable_legacy, legacy_disponible = lire_depensable_fed_frais(carte1)
            if lignes_complement_c1 and legacy_disponible and depensable_legacy > 0:
                montant_legacy = min(depensable_legacy, total_complementaire)

            # Montant reellement regle en especes/CB : le reste moins la part legacy.
            # / Amount actually settled in cash/CC: remainder minus the legacy part.
            montant_paye_en_complement = total_complementaire - montant_legacy

            # Especes : la somme donnee doit couvrir ce montant (0 = compte juste).
            # On verifie AVANT le debit legacy : rien n'est debite si on refuse.
            # / Cash: the given sum must cover it (0 = exact). Checked BEFORE the legacy debit.
            somme_donnee_en_centimes = donnees_paiement["given_sum"]
            somme_donnee_insuffisante = (
                moyen_complement == "espece"
                and somme_donnee_en_centimes > 0
                and somme_donnee_en_centimes < montant_paye_en_complement
            )
            if somme_donnee_insuffisante:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _("Somme donnée insuffisante"),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request,
                    "laboutik/partial/hx_messages.html",
                    context_erreur,
                    status=400,
                )

            if montant_legacy > 0:
                # Juste avant le debit reseau : l'addition de table n'a pas bouge (autre terminal).
                # / Right before the network debit: the table bill has not moved.
                reponse_addition_qui_a_bouge = _refus_si_l_addition_a_bouge_avant_le_debit(
                    request, articles_panier
                )
                if reponse_addition_qui_a_bouge is not None:
                    return reponse_addition_qui_a_bouge
                lignes_pour_fed, lignes_reste = _decouper_lignes_complement(
                    lignes_complement_c1, montant_legacy
                )
                try:
                    transactions_legacy = _debiter_legacy(
                        carte1,
                        _tag_de_la_carte_qui_signe(request),
                        montant_legacy,
                        uuid_transaction,
                    )
                except Exception as erreur_legacy:
                    logger.warning(f"Débit legacy (complément) échoué : {erreur_legacy}")
                    context_erreur = {
                        "action": "initUrlAddition();",
                        "msg_type": "warning",
                        "msg_content": _("Le solde du réseau a changé, rescannez la carte"),
                        "selector_bt_retour": "#messages",
                    }
                    return render(
                        request,
                        "laboutik/partial/hx_messages.html",
                        context_erreur,
                        status=409,
                    )
                lignes_legacy = _repartir_legacy_sur_articles(
                    lignes_pour_fed, transactions_legacy
                )
                # Les parts complément couvertes par le FED sont retirées : il ne reste que les
                # locaux + la part à régler en espèces/CB (lignes_reste).
                # / FED-covered parts removed: only locals + cash/CC part (lignes_reste) remain.
                lignes_nfc_carte1 = lignes_locales_c1 + lignes_reste

            # Le journal d'incident du débit legacy, préparé ici, AVANT le bloc atomic :
            # le débit du réseau est déjà fait et ne s'annule pas. Si le bloc échoue ensuite
            # (solde local insuffisant, égalité de la vente rompue, autre erreur), l'argent
            # est prélevé sur le réseau sans vente ni ligne : ce message permet de le
            # régulariser à la main (montant, carte, uuid de chaque transaction du réseau).
            # / The legacy-debit incident log, prepared BEFORE the atomic block: if the block
            #   fails, the network money is taken without a sale; this message allows a
            #   manual fix (amount, card, uuid of each network transaction).
            uuids_des_transactions_legacy = []
            for transaction_legacy in transactions_legacy:
                uuids_des_transactions_legacy.append(str(transaction_legacy[3]))
            message_d_incident_legacy = ""
            if lignes_legacy:
                message_d_incident_legacy = (
                    f"INCIDENT legacy débité sans LigneArticle (complément, atomic échoué) — "
                    f"uuid_transaction={uuid_transaction} carte={carte_courte(carte1.tag_id)} "
                    f"montant_legacy={montant_legacy} "
                    f"transactions_legacy={', '.join(uuids_des_transactions_legacy)} : "
                    f"régularisation manuelle requise."
                )

            adherent = None
            if adherent_identifie is not None:
                adherent, reponse_de_refus = _declarer_l_adherent_du_complement(
                    request,
                    adherent_identifie,
                    ip_client,
                    message_d_incident_legacy,
                    montant_legacy,
                )
                if reponse_de_refus is not None:
                    return reponse_de_refus

            client_de_la_vente = carte1.user
            if adherent is not None:
                client_de_la_vente = adherent["user"]

            try:
                with db_transaction.atomic():
                    # 6.0) Ouvrir la vente du paiement
                    # Une seule vente pour tout le paiement : ce que paie la carte 1, ce
                    # que paie le réseau, et le reste en espèces ou en CB. La clé
                    # d'idempotence est l'identifiant du paiement, le même que sur les
                    # lignes : un rejeu retrouve cette vente. Un panier en points n'arrive
                    # jamais ici (garde en tête de fonction) : la vente est en euros.
                    # Le client est l'adhérent s'il y en a un, sinon le titulaire de la
                    # carte 1.
                    # / 6.0) Open the payment's sale: one sale for the whole payment. The
                    #   payment id is its idempotency key. Always in euros. The customer
                    #   is the member if there is one, else card 1's holder.
                    # Table avec une addition : on encaisse la vente de l'addition.
                    # / Table with a bill: settle the bill's sale.
                    table_de_l_addition, vente_de_l_addition = _addition_de_table_postee(
                        request.POST
                    )
                    if vente_de_l_addition is not None:
                        vente = reprendre_la_vente_de_l_addition(
                            table_de_l_addition,
                            vente_de_l_addition,
                            _total_de_l_addition_lu(articles_panier),
                            idempotency_key=str(uuid_transaction),
                            client=client_de_la_vente,
                            carte=carte1,
                        )
                    else:
                        vente = ouvrir_vente(
                            origine=SaleOrigin.LABOUTIK,
                            nature=Vente.Nature.VENTE,
                            point_de_vente=point_de_vente,
                            operateur=_operateur_de_la_caisse(request),
                            client=client_de_la_vente,
                            carte=carte1,
                            idempotency_key=str(uuid_transaction),
                            table=table_de_l_addition,
                        )

                    # 6a) Recharges gratuites
                    # Elles n'arrivent pas ici aujourd'hui : une recharge cadeau mêlée à
                    # d'autres articles est refusée plus haut, et seule elle ne laisse
                    # rien à payer (sortie « le solde a changé »). Si une garde change,
                    # elles restent des articles de la MÊME vente, avec l'identifiant du
                    # paiement sur leurs lignes.
                    # / 6a) Free top-ups: unreachable today (guards above). If a guard
                    #   changes, they stay items of the SAME sale, with the payment id.
                    if articles_recharge_gratuite:
                        _executer_recharges(
                            articles_recharge_gratuite,
                            wallet_carte1,
                            carte1,
                            code_methode_paiement="gift",
                            ip_client=ip_client,
                            point_de_vente=point_de_vente,
                            vente=vente,
                            uuid_transaction=uuid_transaction,
                        )

                    # 6b) Débits non-fiduciaires
                    # Une transaction par article, et un règlement par transaction : son
                    # montant et son uuid sont COPIÉS de la transaction renvoyée.
                    # / 6b) Non-fiduciary debits: one payment per transaction, copied
                    #   from the returned transaction.
                    lignes_non_fidu = []
                    for article_nf in articles_non_fiduciaires:
                        asset_nf_cible = article_nf["price"].asset
                        montant_nf = (
                            article_nf["prix_centimes"] * article_nf["quantite"]
                        )
                        transaction_non_fiduciaire = TransactionService.creer_vente(
                            sender_wallet=wallet_carte1,
                            receiver_wallet=asset_nf_cible.wallet_origin,
                            asset=asset_nf_cible,
                            montant_en_centimes=montant_nf,
                            tenant=tenant_courant,
                            card=carte1,
                            ip=ip_client,
                        )
                        pm_nf = MAPPING_ASSET_CATEGORY_PAYMENT_METHOD[
                            asset_nf_cible.category
                        ]
                        ajouter_reglement(
                            vente,
                            moyen=pm_nf,
                            montant=transaction_non_fiduciaire.amount,
                            asset=asset_nf_cible.uuid,
                            carte=carte1,
                            wallet=wallet_carte1,
                            fedow_transaction_uuid=transaction_non_fiduciaire.uuid,
                        )
                        lignes_non_fidu.append(
                            (article_nf, asset_nf_cible, montant_nf, pm_nf)
                        )
                        assets_debites.add(asset_nf_cible)

                    # 6c) Débits fiduciaires cascade carte1
                    # / 6c) Card1 fiduciary cascade debits
                    debits_par_asset_c1 = OrderedDict()
                    for _art_c, asset_c, amount_c, _pm_c in lignes_nfc_carte1:
                        if asset_c is not None:
                            if asset_c not in debits_par_asset_c1:
                                debits_par_asset_c1[asset_c] = 0
                            debits_par_asset_c1[asset_c] += amount_c

                    # Un règlement par transaction : son montant et son uuid sont COPIÉS
                    # de la transaction renvoyée, jamais recalculés depuis les parts.
                    # Jetons cadeau : règlement « jetons » (LG), un vrai règlement
                    # (D8 bis).
                    # / One payment per transaction, copied from it. Gift tokens: LG.
                    for (
                        asset_a_debiter,
                        total_debit_asset,
                    ) in debits_par_asset_c1.items():
                        transaction_de_la_monnaie = TransactionService.creer_vente(
                            sender_wallet=wallet_carte1,
                            receiver_wallet=asset_a_debiter.wallet_origin,
                            asset=asset_a_debiter,
                            montant_en_centimes=total_debit_asset,
                            tenant=tenant_courant,
                            card=carte1,
                            ip=ip_client,
                        )
                        ajouter_reglement(
                            vente,
                            moyen=MAPPING_ASSET_CATEGORY_PAYMENT_METHOD[
                                asset_a_debiter.category
                            ],
                            montant=transaction_de_la_monnaie.amount,
                            asset=asset_a_debiter.uuid,
                            carte=carte1,
                            wallet=wallet_carte1,
                            fedow_transaction_uuid=transaction_de_la_monnaie.uuid,
                        )

                    # 6c bis) Règlements du débit legacy (fait plus haut, hors atomic)
                    # Un règlement par transaction du réseau, lu dans `transactions_legacy`
                    # et non dans les parts (une part a perdu le lien avec sa
                    # transaction). La transaction vit sur le serveur Fedow distant : son
                    # uuid va dans `reference_externe` (`fedow_transaction_uuid` est
                    # réservé aux transactions `fedow_core` locales).
                    # / One payment per network transaction, read from transactions_legacy.
                    #   Remote transaction: its uuid goes to reference_externe.
                    for transaction_legacy in transactions_legacy:
                        asset_legacy_uuid = transaction_legacy[0]
                        montant_legacy_de_la_transaction = transaction_legacy[1]
                        moyen_legacy = transaction_legacy[2]
                        uuid_de_la_transaction_legacy = transaction_legacy[3]
                        ajouter_reglement(
                            vente,
                            moyen=moyen_legacy,
                            montant=montant_legacy_de_la_transaction,
                            asset=asset_legacy_uuid,
                            carte=carte1,
                            reference_externe=str(uuid_de_la_transaction_legacy),
                        )

                    # 6c ter) Règlement du reste, en espèces ou en CB
                    # UN règlement du reste dû (le reste après la carte et le réseau),
                    # jamais la somme donnée par le client : la monnaie rendue n'est pas
                    # un règlement. Pas de règlement de 0 (réseau qui paie tout le reste).
                    # / ONE payment of the amount due, never the amount handed over: the
                    #   change given back is not a payment. No 0 payment.
                    if montant_paye_en_complement > 0:
                        ajouter_reglement(
                            vente,
                            moyen=pm_complement,
                            montant=montant_paye_en_complement,
                        )

                    # 6d) Remplacer les lignes complémentaires (asset=None)
                    # par des lignes espèces/CB
                    # / 6d) Replace complement lines (asset=None) with cash/CC lines
                    lignes_finales = []
                    for art_c, asset_c, amount_c, pm_c in lignes_nfc_carte1:
                        if asset_c is None:
                            # Ligne complémentaire → espèces ou CB
                            # / Complement line → cash or CC
                            lignes_finales.append(
                                (art_c, None, amount_c, pm_complement)
                            )
                        else:
                            lignes_finales.append((art_c, asset_c, amount_c, pm_c))

                    # + lignes_legacy : parts couvertes par le FED (débit déjà fait hors atomic),
                    # avec leur moyen résolu (STRIPE_FED / LOCAL_EURO) et l'uuid de l'asset distant.
                    # / + lignes_legacy: FED-covered parts (already debited outside atomic).
                    toutes_les_lignes = lignes_non_fidu + lignes_finales + lignes_legacy
                    # Une ligne par article : ses débits sont additionnés.
                    # / One line per item: its debits are summed.
                    lignes_creees = _creer_lignes_articles_cascade(
                        lignes_pre_calculees=toutes_les_lignes,
                        uuid_transaction=uuid_transaction,
                        point_de_vente=point_de_vente,
                        vente=vente,
                    )

                    # 6e) Adhésions
                    # / 6e) Memberships
                    if articles_adhesion:
                        lignes_par_product = {}
                        for ligne_creee in lignes_creees:
                            product_uuid_str = str(
                                ligne_creee.pricesold.productsold.product.uuid
                            )
                            if product_uuid_str not in lignes_par_product:
                                lignes_par_product[product_uuid_str] = ligne_creee

                        # Le rattachement passe APRES les debits de la carte 1.
                        # / The card is attached AFTER card 1's debits.
                        if adherent is not None:
                            _rattacher_la_carte_a_l_adherent(adherent, ip_client)

                        for article_ad in articles_adhesion:
                            # Prix libre : le montant choisi par le client.
                            # / Free price: the amount the customer picked.
                            contribution = None
                            montant_libre = article_ad.get("custom_amount_centimes")
                            if montant_libre is not None:
                                contribution = Decimal(montant_libre) / 100

                            membership = _creer_ou_renouveler_adhesion(
                                client_de_la_vente,
                                article_ad["product"],
                                article_ad["price"],
                                contribution_value=contribution,
                                first_name=request.POST.get(
                                    "prenom_adhesion", ""
                                ).strip(),
                                last_name=request.POST.get("nom_adhesion", "").strip(),
                                newsletter=_le_client_accepte_la_newsletter(request),
                            )
                            if membership:
                                product_uuid_ad = str(article_ad["product"].uuid)
                                ligne_ad = lignes_par_product.get(product_uuid_ad)
                                if ligne_ad:
                                    ligne_ad.membership = membership
                                    ligne_ad.save(update_fields=["membership"])
                                _appliquer_les_effets_d_une_adhesion_vendue_en_caisse(
                                    membership, ligne_ad
                                )

                    # 6f) Encaisser la vente, EN DERNIER
                    # `encaisser_vente` vérifie les deux égalités et pose le numéro. Si
                    # elles ne tiennent pas, il lève `EgaliteDeVenteRompue` : tout le bloc
                    # est annulé (lignes, débits locaux, adhésions).
                    # / 6f) Settle the sale, LAST: a broken equality rolls back the block.
                    # Les lignes passent ensuite en V et sortent leur stock.
                    # / Then the lines become VALID and take their stock out.
                    _vente_encaissee, produits_stock_negatif = encaisser_et_valider(
                        vente
                    )

            except SoldeInsuffisant:
                # INCIDENT rarissime : si le legacy a déjà été débité (hors atomic) et que l'atomic
                # local échoue, le FED/TLF fédéré est prélevé SANS LigneArticle → on JOURNALISE pour
                # régularisation manuelle (le legacy n'est pas annulable automatiquement).
                # / Rare INCIDENT: legacy debited but local atomic failed → log for manual fix.
                if message_d_incident_legacy:
                    logger.error(message_d_incident_legacy)
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _(
                        "Solde insuffisant. Le solde a changé depuis la lecture."
                    ),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request, "laboutik/partial/hx_messages.html", context_erreur
                )

            # Cet `except` vient AVANT `except Exception` : sinon l'égalité rompue
            # partirait en erreur 500.
            # / This `except` comes BEFORE `except Exception`: otherwise a 500.
            except EgaliteDeVenteRompue as erreur_d_egalite:
                # Les règlements ne couvrent pas exactement les articles : le bloc atomic
                # a tout annulé (lignes, débits locaux, adhésions). Le débit legacy, fait
                # avant, reste : même journal d'incident que pour un solde insuffisant.
                # La caisse montre son écran d'erreur, jamais une erreur 500.
                # / Broken equality: the atomic block rolled everything back. The legacy
                #   debit stays: same incident log. The register shows its error screen.
                if message_d_incident_legacy:
                    logger.error(message_d_incident_legacy)
                logger.error(
                    f"Vente complément refusée (égalité rompue) — "
                    f"uuid_transaction={uuid_transaction} carte={carte_courte(carte1.tag_id)} : "
                    f"{erreur_d_egalite}"
                )
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _(
                        "Le paiement n'a pas été enregistré : la vente est incohérente. "
                        "Prévenez un responsable du lieu."
                    ),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request,
                    "laboutik/partial/hx_messages.html",
                    context_erreur,
                    status=409,
                )

            except Exception as e:
                # Toute AUTRE exception dans l'atomic : si le legacy a deja ete debite
                # (hors atomic), le local rollback mais le FED/TLF federe reste preleve
                # SANS LigneArticle (orphelin). On JOURNALISE l'incident, avec les uuid
                # des transactions du reseau, puis on relaie l'exception (500 volontaire).
                # Pas de journalisation en base, juste le log.
                # / Any OTHER exception in the atomic: if the legacy debit already happened
                # (outside the atomic), the local rolls back but the federated FED/TLF stays
                # debited WITHOUT LigneArticle (orphan). Log the incident (with the network
                # transaction uuids) then re-raise (500).
                if lignes_legacy:
                    logger.error(
                        f"INCIDENT : débit legacy orphelin (complément, exception atomic) — "
                        f"carte={carte_courte(carte1.tag_id)} montant_legacy_centimes={montant_legacy} "
                        f"transactions_legacy={', '.join(uuids_des_transactions_legacy)} "
                        f"uuid_transaction={uuid_transaction} exception={e}"
                    )
                raise

            # ---------------------------------------------------------- #
            # Succès espèces/CB → affichage
            # / Cash/CC success → display
            # ---------------------------------------------------------- #
            # Avant / apres de la carte (non-fiduciaires, cascade locale, FED) et solde total
            # / Card before / after (non-fiduciary, local cascade, FED) and total balance
            fed_avant_paiement_centimes, fed_disponible = _fed_avant_le_paiement(
                carte1, adherent, depensable_legacy, legacy_disponible, montant_legacy
            )
            carte_pour_le_succes = _carte_pour_l_ecran_de_succes(
                carte=carte1,
                lignes_debitees=lignes_non_fidu + lignes_nfc_carte1,
                fed_avant_paiement_centimes=fed_avant_paiement_centimes,
                fed_disponible=fed_disponible,
                fed_debite_centimes=montant_legacy,
            )
            soldes_apres_paiement = carte_pour_le_succes["soldes"]

            # Regroupement par carte pour l'ecran de succes (un cadre par carte)
            # / Grouped per card for the success screen (one frame per card)
            cartes_apres_paiement = []
            if soldes_apres_paiement:
                cartes_apres_paiement.append(carte_pour_le_succes)

            nouveau_solde_euros = None
            nom_monnaie_principal = ""
            if soldes_apres_paiement:
                nouveau_solde_euros = soldes_apres_paiement[0]["solde_euros"]
                nom_monnaie_principal = soldes_apres_paiement[0]["name"]

            # Monnaie a rendre (en euros), meme regle que payer()
            # / Change to give back (euros), same rule as payer()
            if (
                moyen_complement == "espece"
                and somme_donnee_en_centimes > montant_paye_en_complement
            ):
                donnees_paiement["give_back"] = (
                    somme_donnee_en_centimes - montant_paye_en_complement
                ) / 100

            # Libelle comme le paiement mixte : « paiement mixte (carte TiBillet
            # 10,00 € · espèce 2,00 €) », lu dans les reglements de la vente.
            # / Label like the split payment, read from the sale's payments.
            libelle_du_paiement = _libelle_du_paiement_par_carte_et_complement(
                _uuid_de_la_vente_du_paiement(uuid_transaction)
            )
            context_succes = {
                "currency_data": CURRENCY_DATA,
                "payment": donnees_paiement,
                "monnaie_name": nom_monnaie_principal,
                "moyen_paiement": libelle_du_paiement or moyen_complement,
                "original_payment": None,
                "original_moyen_paiement": _("NFC"),
                "deposit_is_present": False,
                "total": total_centimes / 100,
                "state": state,
                "nouveau_solde": nouveau_solde_euros,
                "card_name": carte1.tag_id,
                "uuid_transaction": str(uuid_transaction),
                "uuid_vente": _uuid_de_la_vente_du_paiement(uuid_transaction),
                "uuid_pv": str(point_de_vente.uuid),
                "soldes_apres_paiement": soldes_apres_paiement,
                "cartes_apres_paiement": cartes_apres_paiement,
                "avertissements_adhesion": adherent["avertissements"] if adherent else [],
                "produits_stock_negatif": produits_stock_negatif,
            }
            return render(
                request,
                "laboutik/partial/hx_return_payment_success.html",
                context_succes,
            )

        elif moyen_complement == "nfc":
            # ---------------------------------------------------------- #
            # 7. Complément 2ème carte NFC
            # / 7. 2nd NFC card complement
            # ---------------------------------------------------------- #
            # Carte 2 : lue au NFC (1er passage), ou renvoyee par l'ecran
            # « reste a payer » quand on regle le reste en especes / CB.
            # / Card 2: read via NFC, or sent back by the remainder screen.
            if moyen_reste_apres_carte2:
                tag_id_carte2 = tag_id_carte2_du_complement
            else:
                tag_id_carte2 = request.POST.get("tag_id", "").upper().strip()

            if not tag_id_carte2:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _("Carte non lue"),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request, "laboutik/partial/hx_messages.html", context_erreur
                )

            # Vérifier que la 2ème carte != la 1ère
            # / Check 2nd card != 1st card
            if tag_id_carte2 == tag_id_carte1:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _(
                        "La 2ème carte est la même que la 1ère. "
                        "Utilisez une carte différente."
                    ),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request, "laboutik/partial/hx_messages.html", context_erreur
                )

            try:
                carte2 = trouver_ou_rapatrier_la_carte(tag_id_carte2)
            except CarteCashless.DoesNotExist:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _("Carte 2 inconnue"),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request, "laboutik/partial/hx_messages.html", context_erreur
                )
            except (FedowInjoignable, CarteDUnLieuNonMigre) as refus_de_la_carte:
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": refus_de_la_carte.message_pour_l_ecran,
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request, "laboutik/partial/hx_messages.html", context_erreur
                )

            wallet_carte2 = _obtenir_ou_creer_wallet(carte2)

            # ===== CRAN LEGACY (C2.5) : le FED de carte1 reporté AVANT la cascade carte2 =====
            # La branche espèces/CB ré-applique le FED legacy de carte1 ; cette branche NFC
            # l'oubliait (bug C). On le reporte ici, AVANT la cascade de carte2, pour que le
            # reste à payer soit juste. CALCUL SEUL : on réduit les lignes complément de carte1,
            # mais le DÉBIT du FED est DIFFÉRÉ au bloc atomic (succès uniquement) — sinon le
            # re-render « insuffisant » débiterait le FED sans créer de ligne (orphelin).
            # / LEGACY tier (C2.5): carry over card1's legacy FED BEFORE card2's cascade so the
            # remaining amount is correct. CALCULATION ONLY: the FED debit is DEFERRED to the
            # success atomic (a re-render would otherwise orphan the debit).
            lignes_legacy_c1 = []
            transactions_legacy_c1 = []
            lignes_pour_fed_c1 = []
            montant_legacy_c1 = 0
            lignes_complement_c1 = [t for t in lignes_nfc_carte1 if t[1] is None]
            lignes_locales_c1 = [t for t in lignes_nfc_carte1 if t[1] is not None]
            total_complement_c1 = sum(
                amount for _a, _u, amount, _p in lignes_complement_c1
            )
            depensable_legacy_c1, dispo_c1 = lire_depensable_fed_frais(carte1)
            if total_complement_c1 > 0 and dispo_c1 and depensable_legacy_c1 > 0:
                montant_legacy_c1 = min(depensable_legacy_c1, total_complement_c1)
            if montant_legacy_c1 > 0:
                # On découpe le complément de carte1 : la part couverte par son FED (différée)
                # et le reste, que la carte2 (puis espèces/CB) devra couvrir.
                # / Split card1's complement: the FED-covered part (deferred) and the rest.
                lignes_pour_fed_c1, lignes_reste_c1 = _decouper_lignes_complement(
                    lignes_complement_c1, montant_legacy_c1
                )
                lignes_nfc_carte1 = lignes_locales_c1 + lignes_reste_c1

            # Cascade sur la 2ème carte pour le reste
            # / Cascade on 2nd card for the remainder
            soldes_cascade_carte2 = _soldes_de_la_cascade_fiduciaire(
                wallet_carte2, assets_accessibles
            )

            # Construire les lignes carte2 à partir des lignes complémentaires carte1
            # / Build card2 lines from card1 complement lines
            lignes_nfc_carte2 = []
            soldes_restants_c2 = OrderedDict()
            for asset_c, solde_c in soldes_cascade_carte2.items():
                soldes_restants_c2[asset_c] = solde_c

            assets_debites_carte2 = set()
            total_reste_apres_carte2 = 0

            for art_c, asset_c, amount_c, pm_c in lignes_nfc_carte1:
                if asset_c is not None:
                    # Ligne carte1 → déjà couverte, garder telle quelle
                    # / Card1 line → already covered, keep as-is
                    continue

                # Ligne complémentaire → essayer la cascade carte2
                # / Complement line → try card2 cascade
                reste_complement = amount_c
                for asset_c2, solde_c2 in soldes_restants_c2.items():
                    if reste_complement <= 0:
                        break
                    if solde_c2 <= 0:
                        continue

                    debit_c2 = min(solde_c2, reste_complement)
                    pm_c2 = MAPPING_ASSET_CATEGORY_PAYMENT_METHOD[
                        asset_c2.category
                    ]
                    lignes_nfc_carte2.append((art_c, asset_c2, debit_c2, pm_c2))
                    soldes_restants_c2[asset_c2] -= debit_c2
                    reste_complement -= debit_c2
                    assets_debites_carte2.add(asset_c2)

                if reste_complement > 0:
                    total_reste_apres_carte2 += reste_complement
                    lignes_nfc_carte2.append((art_c, None, reste_complement, None))

            # ===== CRAN LEGACY (C3) : la 2ème carte du réseau couvre le reste avec son FED =====
            # Si la cascade LOCALE de la carte2 ne suffit pas et que la carte2 est liée à un user,
            # on tente son dépensable fédéré (FED réseau). TOUT-OU-RIEN : on ne débite le legacy que
            # s'il couvre TOUT le reste — sinon le re-render « insuffisant » jetterait la carte2 et le
            # débit serait perdu. Le solde non couvert part en espèces/CB au tour suivant (FED intact).
            # / LEGACY tier (C3): the 2nd networked card covers the remainder with its FED. ALL-OR-
            # NOTHING (a partial debit would be lost by the re-render). Otherwise cash/CC next round.
            lignes_legacy_c2 = []
            transactions_legacy_c2 = []
            montant_legacy_c2 = 0
            depensable_legacy_c2, legacy_dispo_c2 = lire_depensable_fed_frais(carte2)
            if (
                total_reste_apres_carte2 > 0
                and legacy_dispo_c2
                and depensable_legacy_c2 >= total_reste_apres_carte2
            ):
                montant_legacy_c2 = total_reste_apres_carte2
            # Un seul controle, avant le 1er debit reseau de cette branche : celui de
            # carte2, puis celui (differe) de carte1.
            # / One check, before this branch's first network debit (card2, then card1).
            if montant_legacy_c2 > 0 or montant_legacy_c1 > 0:
                # Juste avant le debit reseau : l'addition de table n'a pas bouge (autre terminal).
                # / Right before the network debit: the table bill has not moved.
                reponse_addition_qui_a_bouge = _refus_si_l_addition_a_bouge_avant_le_debit(
                    request, articles_panier
                )
                if reponse_addition_qui_a_bouge is not None:
                    return reponse_addition_qui_a_bouge
            if montant_legacy_c2 > 0:
                # Les lignes complément (asset=None) de la carte2 sont entièrement couvertes par le FED.
                # / The card2 complement lines (asset=None) are fully covered by FED.
                lignes_complement_c2 = [t for t in lignes_nfc_carte2 if t[1] is None]
                lignes_couvertes_locales_c2 = [
                    t for t in lignes_nfc_carte2 if t[1] is not None
                ]
                lignes_pour_fed_c2, lignes_reste_c2 = _decouper_lignes_complement(
                    lignes_complement_c2, montant_legacy_c2
                )
                try:
                    transactions_legacy_c2 = _debiter_legacy(
                        carte2,
                        _tag_de_la_carte_qui_signe(request),
                        montant_legacy_c2,
                        uuid_transaction,
                    )
                except Exception as erreur_legacy_c2:
                    logger.warning(
                        f"Débit legacy (2ème carte) échoué : {erreur_legacy_c2}"
                    )
                    context_erreur = {
                        "action": "initUrlAddition();",
                        "msg_type": "warning",
                        "msg_content": _(
                            "Le solde du réseau a changé, rescannez la carte"
                        ),
                        "selector_bt_retour": "#messages",
                    }
                    return render(
                        request,
                        "laboutik/partial/hx_messages.html",
                        context_erreur,
                        status=409,
                    )
                lignes_legacy_c2 = _repartir_legacy_sur_articles(
                    lignes_pour_fed_c2, transactions_legacy_c2
                )
                # Le FED a couvert tout le reste : plus aucune ligne complément sur la carte2.
                # / FED covered the whole remainder: no complement line left on card2.
                lignes_nfc_carte2 = lignes_couvertes_locales_c2 + lignes_reste_c2
                total_reste_apres_carte2 = 0

            if total_reste_apres_carte2 > 0 and not moyen_reste_apres_carte2:
                # Encore insuffisant → re-render complémentaire sans bouton 2ème carte
                # / Still insufficient → re-render complement without 2nd card button
                debits_affichage_c1 = OrderedDict()
                for _art, asset_l, amount_l, _pm in lignes_nfc_carte1:
                    if asset_l is not None:
                        if asset_l not in debits_affichage_c1:
                            debits_affichage_c1[asset_l] = 0
                        debits_affichage_c1[asset_l] += amount_l

                debits_affichage_c2 = OrderedDict()
                for _art, asset_l, amount_l, _pm in lignes_nfc_carte2:
                    if asset_l is not None:
                        if asset_l not in debits_affichage_c2:
                            debits_affichage_c2[asset_l] = 0
                        debits_affichage_c2[asset_l] += amount_l

                detail_cascade_affichage = []
                for asset_d, montant_d in debits_affichage_c1.items():
                    detail_cascade_affichage.append(
                        {
                            "name": f"{asset_d.name} ({carte1.number})",
                            "montant_euros": f"{montant_d / 100:.2f}",
                        }
                    )
                for asset_d, montant_d in debits_affichage_c2.items():
                    detail_cascade_affichage.append(
                        {
                            "name": f"{asset_d.name} ({carte2.number})",
                            "montant_euros": f"{montant_d / 100:.2f}",
                        }
                    )
                # Le FED de la carte 1 sera débité à la fin du paiement : il compte déjà
                # dans le reste, l'écran le montre donc. La carte 2 n'a pas de FED ici :
                # son FED n'est pris que s'il couvre tout le reste.
                # / Card 1's FED, debited at the end, already counts in the remainder.
                # Card 2 has none here: its FED is only taken if it covers everything.
                if montant_legacy_c1 > 0:
                    detail_cascade_affichage.append(
                        {
                            "name": f"TiBillet ({carte1.number})",
                            "montant_euros": f"{montant_legacy_c1 / 100:.2f}",
                        }
                    )

                # Resérialiser cascade carte1 pour le re-render
                # / Re-serialize card1 cascade for re-render
                cascade_json_rerender = json_module.dumps(
                    [
                        [str(asset.uuid), montant]
                        for asset, montant in debits_affichage_c1.items()
                    ]
                )

                total_nfc_carte1_centimes = sum(debits_affichage_c1.values())
                total_nfc_carte2_centimes = sum(debits_affichage_c2.values())
                context_complement = {
                    "action": "initUrlAddition();",
                    "tag_id_carte1": tag_id_carte1,
                    # Carte 2 : affichee dans l'addition, et renvoyee par le
                    # formulaire pour regler le reste en especes / CB.
                    # / Card 2: shown in the bill, and sent back by the form.
                    "tag_id_carte2": tag_id_carte2,
                    # Affiches a l'ecran a la place des tags NFC.
                    # / Shown instead of the NFC tags.
                    "numero_imprime_carte1": carte1.number,
                    "numero_imprime_carte2": carte2.number,
                    "total_nfc_carte2_euros": f"{total_nfc_carte2_centimes / 100:.2f}",
                    "detail_cascade": detail_cascade_affichage,
                    "cascade_carte1_json": cascade_json_rerender,
                    "total_nfc_carte1": total_nfc_carte1_centimes,
                    # Montant affiché : local + FED. Le champ caché ci-dessus reste local.
                    # / Shown amount: local + FED. The hidden field above stays local.
                    "total_nfc_carte1_euros": (
                        f"{(total_nfc_carte1_centimes + montant_legacy_c1) / 100:.2f}"
                    ),
                    "total_panier_euros": f"{total_centimes / 100:.2f}",
                    "reste_euros": f"{total_reste_apres_carte2 / 100:.2f}",
                    "accepte_especes": point_de_vente.accepte_especes,
                    "accepte_carte_bancaire": point_de_vente.accepte_carte_bancaire,
                    "autoriser_2eme_carte": False,
                }
                return render(
                    request,
                    "laboutik/partial/hx_complement_paiement.html",
                    context_complement,
                )

            # Reste apres la carte 2, regle en especes / CB.
            # Les parts non couvertes (asset=None) deviennent des lignes especes / CB.
            # Controle de la somme donnee AVANT tout debit (legacy carte1 compris).
            # / Remainder after card 2, paid in cash / CC. Given-sum check BEFORE any debit.
            lignes_reste_apres_carte2 = []
            if total_reste_apres_carte2 > 0:
                if moyen_reste_apres_carte2 == "espece":
                    pm_reste = PaymentMethod.CASH
                else:
                    pm_reste = PaymentMethod.CC

                somme_donnee_en_centimes = donnees_paiement["given_sum"]
                somme_donnee_insuffisante = (
                    moyen_reste_apres_carte2 == "espece"
                    and somme_donnee_en_centimes > 0
                    and somme_donnee_en_centimes < total_reste_apres_carte2
                )
                if somme_donnee_insuffisante:
                    context_erreur = {
                        "action": "initUrlAddition();",
                        "msg_type": "warning",
                        "msg_content": _("Somme donnée insuffisante"),
                        "selector_bt_retour": "#messages",
                    }
                    return render(
                        request,
                        "laboutik/partial/hx_messages.html",
                        context_erreur,
                        status=400,
                    )

                for art_r, asset_r, amount_r, _pm_r in lignes_nfc_carte2:
                    if asset_r is None:
                        lignes_reste_apres_carte2.append(
                            (art_r, None, amount_r, pm_reste)
                        )

                # Monnaie a rendre (en euros), meme regle que payer()
                # / Change to give back (euros), same rule as payer()
                if (
                    moyen_reste_apres_carte2 == "espece"
                    and somme_donnee_en_centimes > total_reste_apres_carte2
                ):
                    donnees_paiement["give_back"] = (
                        somme_donnee_en_centimes - total_reste_apres_carte2
                    ) / 100

            # Carte2 couvre tout le reste (ou le reste est regle en especes / CB) → on finalise.
            # Débit DIFFÉRÉ du FED legacy de carte1 (calculé plus haut) : on ne le débite
            # que maintenant, une fois sûr que le paiement se finalise. Hors atomic (appel
            # réseau), fail-fast : si le solde réseau a changé, on rescanne, aucun débit local.
            # / Card1's deferred legacy FED debit (network call, fail-fast), only now that the
            # payment completes.
            if montant_legacy_c1 > 0:
                try:
                    transactions_legacy_c1 = _debiter_legacy(
                        carte1,
                        _tag_de_la_carte_qui_signe(request),
                        montant_legacy_c1,
                        uuid_transaction,
                    )
                except Exception as erreur_legacy_c1:
                    logger.warning(
                        f"Débit legacy (carte1, complément NFC) échoué : {erreur_legacy_c1}"
                    )
                    # Le réseau de la carte 2 est débité plus haut, et ce débit ne
                    # s'annule pas : l'argent de la carte 2 est pris sans vente ni
                    # ligne. On le journalise pour une régularisation à la main
                    # (montant, carte 2, uuid de chaque transaction du réseau).
                    # / Card 2's network debit (above) cannot be undone: its money is
                    #   taken without a sale. Logged for a manual fix.
                    if transactions_legacy_c2:
                        uuids_des_transactions_legacy_c2 = []
                        for transaction_legacy_c2 in transactions_legacy_c2:
                            uuids_des_transactions_legacy_c2.append(
                                str(transaction_legacy_c2[3])
                            )
                        logger.error(
                            f"INCIDENT legacy débité sans LigneArticle (2ème carte, "
                            f"débit legacy de la carte 1 échoué) — "
                            f"uuid_transaction={uuid_transaction} "
                            f"carte2={carte_courte(carte2.tag_id)} "
                            f"montant_legacy={montant_legacy_c2} "
                            f"transactions_legacy="
                            f"{', '.join(uuids_des_transactions_legacy_c2)} : "
                            f"régularisation manuelle requise."
                        )
                    context_erreur = {
                        "action": "initUrlAddition();",
                        "msg_type": "warning",
                        "msg_content": _(
                            "Le solde du réseau a changé, rescannez la carte"
                        ),
                        "selector_bt_retour": "#messages",
                    }
                    return render(
                        request,
                        "laboutik/partial/hx_messages.html",
                        context_erreur,
                        status=409,
                    )
                lignes_legacy_c1 = _repartir_legacy_sur_articles(
                    lignes_pour_fed_c1, transactions_legacy_c1
                )

            # Le journal d'incident des débits legacy, préparé ici, AVANT le bloc
            # atomic : les débits du réseau des DEUX cartes sont déjà faits et ne
            # s'annulent pas. Si le bloc échoue ensuite (solde local insuffisant,
            # égalité de la vente rompue), l'argent est prélevé sur le réseau sans
            # vente ni ligne : ce message unique permet de le régulariser à la main
            # (pour chaque carte débitée : la carte, le montant, l'uuid de chaque
            # transaction du réseau).
            # / The legacy-debit incident log, prepared BEFORE the atomic block: both
            #   cards' network debits cannot be undone. One message covering each
            #   debited card (card, amount, transaction uuids), for a manual fix.
            uuids_des_transactions_legacy_c1 = []
            for transaction_legacy_c1 in transactions_legacy_c1:
                uuids_des_transactions_legacy_c1.append(str(transaction_legacy_c1[3]))
            uuids_des_transactions_legacy_c2 = []
            for transaction_legacy_c2 in transactions_legacy_c2:
                uuids_des_transactions_legacy_c2.append(str(transaction_legacy_c2[3]))

            debits_legacy_a_journaliser = []
            if transactions_legacy_c1:
                debits_legacy_a_journaliser.append(
                    f"carte1={carte_courte(carte1.tag_id)} montant_legacy={montant_legacy_c1} "
                    f"transactions_legacy={', '.join(uuids_des_transactions_legacy_c1)}"
                )
            if transactions_legacy_c2:
                debits_legacy_a_journaliser.append(
                    f"carte2={carte_courte(carte2.tag_id)} montant_legacy={montant_legacy_c2} "
                    f"transactions_legacy={', '.join(uuids_des_transactions_legacy_c2)}"
                )
            message_d_incident_legacy = ""
            if debits_legacy_a_journaliser:
                message_d_incident_legacy = (
                    f"INCIDENT legacy débité sans LigneArticle (2ème carte, atomic échoué) — "
                    f"uuid_transaction={uuid_transaction} "
                    f"{' ; '.join(debits_legacy_a_journaliser)} : "
                    f"régularisation manuelle requise."
                )

            adherent = None
            if adherent_identifie is not None:
                adherent, reponse_de_refus = _declarer_l_adherent_du_complement(
                    request,
                    adherent_identifie,
                    ip_client,
                    message_d_incident_legacy,
                    montant_legacy_c1 + montant_legacy_c2,
                )
                if reponse_de_refus is not None:
                    return reponse_de_refus

            client_de_la_vente = carte1.user
            if adherent is not None:
                client_de_la_vente = adherent["user"]

            # Carte2 couvre tout le reste (ou le reste est réglé en espèces / CB) →
            # bloc atomic
            # / Card2 covers all remainder (or the rest is paid in cash / CC) → atomic
            try:
                with db_transaction.atomic():
                    # Ouvrir la vente du paiement
                    # Une seule vente pour tout le paiement : ce que paient les deux
                    # cartes, ce que paie le réseau pour chacune, et le reste en
                    # espèces ou en CB. La clé d'idempotence est l'identifiant du
                    # paiement, le même que sur les lignes : un rejeu retrouve cette
                    # vente. Un panier en points n'arrive jamais ici (garde en tête de
                    # fonction) : la vente est en euros. La carte de la vente est la
                    # carte 1. Le client est l'adhérent s'il y en a un, sinon le
                    # titulaire de la carte 1.
                    # / Open the payment's sale: one sale for the whole payment. The
                    #   payment id is its idempotency key. Always in euros. The sale's
                    #   card is card 1; the customer is the member, else card 1's holder.
                    # Table avec une addition : on encaisse la vente de l'addition.
                    # / Table with a bill: settle the bill's sale.
                    table_de_l_addition, vente_de_l_addition = _addition_de_table_postee(
                        request.POST
                    )
                    if vente_de_l_addition is not None:
                        vente = reprendre_la_vente_de_l_addition(
                            table_de_l_addition,
                            vente_de_l_addition,
                            _total_de_l_addition_lu(articles_panier),
                            idempotency_key=str(uuid_transaction),
                            client=client_de_la_vente,
                            carte=carte1,
                        )
                    else:
                        vente = ouvrir_vente(
                            origine=SaleOrigin.LABOUTIK,
                            nature=Vente.Nature.VENTE,
                            point_de_vente=point_de_vente,
                            operateur=_operateur_de_la_caisse(request),
                            client=client_de_la_vente,
                            carte=carte1,
                            idempotency_key=str(uuid_transaction),
                            table=table_de_l_addition,
                        )

                    # Recharges gratuites
                    # Elles n'arrivent pas ici aujourd'hui : une recharge cadeau mêlée à
                    # d'autres articles est refusée en tête de fonction, et seule elle
                    # ne laisse rien à payer (sortie « le solde a changé »). Si une
                    # garde change, elles restent des articles de la MÊME vente, avec
                    # l'identifiant du paiement sur leurs lignes.
                    # / Free top-ups: unreachable today (guards above). If a guard
                    #   changes, they stay items of the SAME sale, with the payment id.
                    if articles_recharge_gratuite:
                        _executer_recharges(
                            articles_recharge_gratuite,
                            wallet_carte1,
                            carte1,
                            code_methode_paiement="gift",
                            ip_client=ip_client,
                            point_de_vente=point_de_vente,
                            vente=vente,
                            uuid_transaction=uuid_transaction,
                        )

                    # Débits non-fiduciaires carte1
                    # Ils n'arrivent pas ici aujourd'hui : un tarif non fiduciaire porte
                    # une monnaie de points ou de temps, et la garde en tête de fonction
                    # refuse un panier en points. Si elle change, chaque transaction
                    # reste un règlement de la vente, COPIÉ de la transaction renvoyée,
                    # avec la carte 1 et son portefeuille.
                    # / Card1 non-fiduciary debits: unreachable today (points guard). If
                    #   it changes, one payment per transaction, copied from it.
                    lignes_non_fidu = []
                    for article_nf in articles_non_fiduciaires:
                        asset_nf_cible = article_nf["price"].asset
                        montant_nf = (
                            article_nf["prix_centimes"] * article_nf["quantite"]
                        )
                        transaction_non_fiduciaire = TransactionService.creer_vente(
                            sender_wallet=wallet_carte1,
                            receiver_wallet=asset_nf_cible.wallet_origin,
                            asset=asset_nf_cible,
                            montant_en_centimes=montant_nf,
                            tenant=tenant_courant,
                            card=carte1,
                            ip=ip_client,
                        )
                        pm_nf = MAPPING_ASSET_CATEGORY_PAYMENT_METHOD[
                            asset_nf_cible.category
                        ]
                        ajouter_reglement(
                            vente,
                            moyen=pm_nf,
                            montant=transaction_non_fiduciaire.amount,
                            asset=asset_nf_cible.uuid,
                            carte=carte1,
                            wallet=wallet_carte1,
                            fedow_transaction_uuid=transaction_non_fiduciaire.uuid,
                        )
                        lignes_non_fidu.append(
                            (article_nf, asset_nf_cible, montant_nf, pm_nf)
                        )
                        assets_debites.add(asset_nf_cible)

                    # Débits cascade carte1 (lignes avec asset != None)
                    # / Card1 cascade debits (lines with asset != None)
                    debits_par_asset_c1 = OrderedDict()
                    for _art_c, asset_c, amount_c, _pm_c in lignes_nfc_carte1:
                        if asset_c is not None:
                            if asset_c not in debits_par_asset_c1:
                                debits_par_asset_c1[asset_c] = 0
                            debits_par_asset_c1[asset_c] += amount_c

                    # Un règlement par transaction : son montant et son uuid sont COPIÉS
                    # de la transaction renvoyée, jamais recalculés depuis les parts.
                    # Il porte la carte 1 et son portefeuille. Jetons cadeau : règlement
                    # « jetons » (LG), un vrai règlement (D8 bis).
                    # / One payment per transaction, copied from it, with card 1 and its
                    #   wallet. Gift tokens: LG.
                    for (
                        asset_a_debiter,
                        total_debit_asset,
                    ) in debits_par_asset_c1.items():
                        transaction_de_la_monnaie_c1 = TransactionService.creer_vente(
                            sender_wallet=wallet_carte1,
                            receiver_wallet=asset_a_debiter.wallet_origin,
                            asset=asset_a_debiter,
                            montant_en_centimes=total_debit_asset,
                            tenant=tenant_courant,
                            card=carte1,
                            ip=ip_client,
                        )
                        ajouter_reglement(
                            vente,
                            moyen=MAPPING_ASSET_CATEGORY_PAYMENT_METHOD[
                                asset_a_debiter.category
                            ],
                            montant=transaction_de_la_monnaie_c1.amount,
                            asset=asset_a_debiter.uuid,
                            carte=carte1,
                            wallet=wallet_carte1,
                            fedow_transaction_uuid=transaction_de_la_monnaie_c1.uuid,
                        )

                    # Débits cascade carte2
                    # / Card2 cascade debits
                    debits_par_asset_c2 = OrderedDict()
                    for _art_c2, asset_c2, amount_c2, _pm_c2 in lignes_nfc_carte2:
                        if asset_c2 is not None:
                            if asset_c2 not in debits_par_asset_c2:
                                debits_par_asset_c2[asset_c2] = 0
                            debits_par_asset_c2[asset_c2] += amount_c2

                    # Même règle que pour la carte 1, mais chaque règlement porte la
                    # carte 2 et SON portefeuille : c'est elle qui a payé.
                    # / Same rule as card 1, but each payment carries card 2 and ITS
                    #   wallet: card 2 paid.
                    for (
                        asset_a_debiter_c2,
                        total_debit_c2,
                    ) in debits_par_asset_c2.items():
                        transaction_de_la_monnaie_c2 = TransactionService.creer_vente(
                            sender_wallet=wallet_carte2,
                            receiver_wallet=asset_a_debiter_c2.wallet_origin,
                            asset=asset_a_debiter_c2,
                            montant_en_centimes=total_debit_c2,
                            tenant=tenant_courant,
                            card=carte2,
                            ip=ip_client,
                        )
                        ajouter_reglement(
                            vente,
                            moyen=MAPPING_ASSET_CATEGORY_PAYMENT_METHOD[
                                asset_a_debiter_c2.category
                            ],
                            montant=transaction_de_la_monnaie_c2.amount,
                            asset=asset_a_debiter_c2.uuid,
                            carte=carte2,
                            wallet=wallet_carte2,
                            fedow_transaction_uuid=transaction_de_la_monnaie_c2.uuid,
                        )

                    # Règlements des débits legacy (faits plus haut, hors atomic)
                    # Un règlement par transaction du réseau, lu dans les transactions
                    # renvoyées et non dans les parts (une part a perdu le lien avec sa
                    # transaction). Chaque règlement porte la carte débitée : la carte 1
                    # pour ses transactions, la carte 2 pour les siennes. La transaction
                    # vit sur le serveur Fedow distant : son uuid va dans
                    # `reference_externe` (`fedow_transaction_uuid` est réservé aux
                    # transactions `fedow_core` locales).
                    # / One payment per network transaction, with the debited card.
                    #   Remote transaction: its uuid goes to reference_externe.
                    for transaction_legacy_c1 in transactions_legacy_c1:
                        ajouter_reglement(
                            vente,
                            moyen=transaction_legacy_c1[2],
                            montant=transaction_legacy_c1[1],
                            asset=transaction_legacy_c1[0],
                            carte=carte1,
                            reference_externe=str(transaction_legacy_c1[3]),
                        )
                    for transaction_legacy_c2 in transactions_legacy_c2:
                        ajouter_reglement(
                            vente,
                            moyen=transaction_legacy_c2[2],
                            montant=transaction_legacy_c2[1],
                            asset=transaction_legacy_c2[0],
                            carte=carte2,
                            reference_externe=str(transaction_legacy_c2[3]),
                        )

                    # Règlement du reste après les deux cartes, en espèces ou en CB
                    # UN règlement du reste dû, jamais la somme donnée par le client :
                    # la monnaie rendue n'est pas un règlement. Pas de règlement de 0 :
                    # quand les cartes couvrent tout, il n'y a pas de reste.
                    # / ONE payment of the amount due, never the amount handed over.
                    #   No 0 payment: when the cards cover everything, there is no rest.
                    if lignes_reste_apres_carte2:
                        ajouter_reglement(
                            vente,
                            moyen=pm_reste,
                            montant=total_reste_apres_carte2,
                        )

                    # Créer les LigneArticle pour carte1 (lignes NFC couvertes)
                    # / Create LigneArticle for card1 (covered NFC lines)
                    lignes_couvertes_c1 = [
                        (art, asset, amount, pm)
                        for art, asset, amount, pm in lignes_nfc_carte1
                        if asset is not None
                    ]
                    lignes_couvertes_c2 = [
                        (art, asset, amount, pm)
                        for art, asset, amount, pm in lignes_nfc_carte2
                        if asset is not None
                    ]

                    # + lignes_legacy_c2 : parts couvertes par le FED de la carte2 (débit déjà fait
                    # hors atomic), avec leur moyen résolu (STRIPE_FED / LOCAL_EURO) et l'uuid distant.
                    # / + lignes_legacy_c2: card2 FED-covered parts (already debited outside atomic).
                    # + lignes_reste_apres_carte2 : le reste regle en especes / CB.
                    # / + remainder paid in cash / CC.
                    toutes_les_lignes = (
                        lignes_non_fidu
                        + lignes_couvertes_c1
                        + lignes_couvertes_c2
                        + lignes_legacy_c1
                        + lignes_legacy_c2
                        + lignes_reste_apres_carte2
                    )
                    # Une ligne par article : ses débits (carte 1, carte 2, reste)
                    # sont additionnés. Seuls les règlements disent quelle carte a payé.
                    # / One line per item; only the payments say which card paid.
                    lignes_creees = _creer_lignes_articles_cascade(
                        lignes_pre_calculees=toutes_les_lignes,
                        uuid_transaction=uuid_transaction,
                        point_de_vente=point_de_vente,
                        vente=vente,
                    )

                    # Adhésions
                    # / Memberships
                    if articles_adhesion:
                        lignes_par_product = {}
                        for ligne_creee in lignes_creees:
                            product_uuid_str = str(
                                ligne_creee.pricesold.productsold.product.uuid
                            )
                            if product_uuid_str not in lignes_par_product:
                                lignes_par_product[product_uuid_str] = ligne_creee

                        # Le rattachement passe APRES les debits de la carte 1.
                        # / The card is attached AFTER card 1's debits.
                        if adherent is not None:
                            _rattacher_la_carte_a_l_adherent(adherent, ip_client)

                        for article_ad in articles_adhesion:
                            # Prix libre : le montant choisi par le client.
                            # / Free price: the amount the customer picked.
                            contribution = None
                            montant_libre = article_ad.get("custom_amount_centimes")
                            if montant_libre is not None:
                                contribution = Decimal(montant_libre) / 100

                            membership = _creer_ou_renouveler_adhesion(
                                client_de_la_vente,
                                article_ad["product"],
                                article_ad["price"],
                                contribution_value=contribution,
                                first_name=request.POST.get(
                                    "prenom_adhesion", ""
                                ).strip(),
                                last_name=request.POST.get("nom_adhesion", "").strip(),
                                newsletter=_le_client_accepte_la_newsletter(request),
                            )
                            if membership:
                                product_uuid_ad = str(article_ad["product"].uuid)
                                ligne_ad = lignes_par_product.get(product_uuid_ad)
                                if ligne_ad:
                                    ligne_ad.membership = membership
                                    ligne_ad.save(update_fields=["membership"])
                                _appliquer_les_effets_d_une_adhesion_vendue_en_caisse(
                                    membership, ligne_ad
                                )

                    # Encaisser la vente, EN DERNIER
                    # `encaisser_vente` vérifie les deux égalités et pose le numéro. Si
                    # elles ne tiennent pas, il lève `EgaliteDeVenteRompue` : tout le bloc
                    # est annulé (lignes, débits locaux des deux cartes, adhésions).
                    # / Settle the sale, LAST: a broken equality rolls back the block.
                    # Les lignes passent ensuite en V et sortent leur stock.
                    # / Then the lines become VALID and take their stock out.
                    _vente_encaissee, produits_stock_negatif = encaisser_et_valider(
                        vente
                    )

            except SoldeInsuffisant:
                # INCIDENT rarissime : le legacy d'une carte (ou des deux) a été débité
                # hors atomic, puis l'atomic local a échoué : l'argent du réseau est
                # prélevé SANS vente ni ligne. On JOURNALISE pour une régularisation à la
                # main (le legacy ne s'annule pas automatiquement).
                # / Rare INCIDENT: legacy debited, local atomic failed → log for manual fix.
                if message_d_incident_legacy:
                    logger.error(message_d_incident_legacy)
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _(
                        "Solde insuffisant. Le solde a changé depuis la lecture."
                    ),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request, "laboutik/partial/hx_messages.html", context_erreur
                )

            # Cet `except` vient AVANT `except Exception` : sinon l'égalité rompue
            # partirait en erreur 500.
            # / This `except` comes BEFORE `except Exception`: otherwise a 500.
            except EgaliteDeVenteRompue as erreur_d_egalite:
                # Les règlements ne couvrent pas exactement les articles : le bloc atomic
                # a tout annulé (lignes, débits locaux, adhésions). Les débits legacy,
                # faits avant, restent : même journal d'incident que pour un solde
                # insuffisant. La caisse montre son écran d'erreur, jamais une erreur 500.
                # / Broken equality: the atomic block rolled everything back. The legacy
                #   debits stay: same incident log. The register shows its error screen.
                if message_d_incident_legacy:
                    logger.error(message_d_incident_legacy)
                logger.error(
                    f"Vente 2ème carte refusée (égalité rompue) — "
                    f"uuid_transaction={uuid_transaction} carte1={carte_courte(carte1.tag_id)} "
                    f"carte2={carte_courte(carte2.tag_id)} : {erreur_d_egalite}"
                )
                context_erreur = {
                    "action": "initUrlAddition();",
                    "msg_type": "warning",
                    "msg_content": _(
                        "Le paiement n'a pas été enregistré : la vente est incohérente. "
                        "Prévenez un responsable du lieu."
                    ),
                    "selector_bt_retour": "#messages",
                }
                return render(
                    request,
                    "laboutik/partial/hx_messages.html",
                    context_erreur,
                    status=409,
                )

            except Exception as e:
                # Toute AUTRE exception dans l'atomic : le local est annulé, mais les
                # débits du réseau (d'une carte ou des deux), faits avant, restent
                # prélevés SANS vente ni ligne. On JOURNALISE l'incident avec le message
                # préparé avant l'atomic (pour chaque carte débitée : la carte, le
                # montant, les uuid), plus l'exception, puis on relaie l'exception
                # (500 volontaire). Pas de journalisation en base.
                # / Any OTHER exception in the atomic: the network debits of one or both
                #   cards stay taken without a sale. Log the prepared incident message
                #   plus the exception, then re-raise (500).
                if message_d_incident_legacy:
                    logger.error(
                        f"{message_d_incident_legacy} Exception imprévue dans l'atomic : {e}"
                    )
                raise

            # Succès 2ème carte → avant / apres, un cadre par carte a l'ecran.
            # Les non-fiduciaires sont débités sur la carte 1.
            # / 2nd card success → before / after, one frame per card on screen.
            fed_avant_paiement_c1, fed_disponible_c1 = _fed_avant_le_paiement(
                carte1, adherent, depensable_legacy_c1, dispo_c1, montant_legacy_c1
            )
            carte1_pour_le_succes = _carte_pour_l_ecran_de_succes(
                carte=carte1,
                lignes_debitees=lignes_non_fidu + lignes_couvertes_c1,
                fed_avant_paiement_centimes=fed_avant_paiement_c1,
                fed_disponible=fed_disponible_c1,
                fed_debite_centimes=montant_legacy_c1,
            )
            carte2_pour_le_succes = _carte_pour_l_ecran_de_succes(
                carte=carte2,
                lignes_debitees=lignes_couvertes_c2,
                fed_avant_paiement_centimes=depensable_legacy_c2,
                fed_disponible=legacy_dispo_c2,
                fed_debite_centimes=montant_legacy_c2,
            )
            soldes_carte1 = carte1_pour_le_succes["soldes"]
            soldes_carte2 = carte2_pour_le_succes["soldes"]

            # Une entree par carte qui a vraiment paye
            # / One entry per card that actually paid
            cartes_apres_paiement = []
            if soldes_carte1:
                cartes_apres_paiement.append(carte1_pour_le_succes)
            if soldes_carte2:
                cartes_apres_paiement.append(carte2_pour_le_succes)

            # Liste a plat, gardee pour nouveau_solde / monnaie_name
            # / Flat list, kept for nouveau_solde / monnaie_name
            soldes_apres_paiement = soldes_carte1 + soldes_carte2

            nouveau_solde_euros = None
            nom_monnaie_principal = ""
            if soldes_apres_paiement:
                nouveau_solde_euros = soldes_apres_paiement[0]["solde_euros"]
                nom_monnaie_principal = soldes_apres_paiement[0]["name"]

            # Moyen affiche : « NFC » si les cartes ont tout paye.
            # / Shown method: "NFC" when the cards paid everything.
            # Reste paye en especes ou CB : libelle comme le paiement mixte,
            # « paiement mixte (carte TiBillet 10,00 € · espèce 2,00 €) ».
            # / Rest paid in cash or card: label like the split payment.
            if lignes_reste_apres_carte2:
                moyen_paiement_affiche = (
                    _libelle_du_paiement_par_carte_et_complement(
                        _uuid_de_la_vente_du_paiement(uuid_transaction)
                    )
                    or moyen_reste_apres_carte2
                )
            else:
                moyen_paiement_affiche = _("NFC")
            original_payment_affiche = None

            context_succes = {
                "currency_data": CURRENCY_DATA,
                "payment": donnees_paiement,
                "monnaie_name": nom_monnaie_principal,
                "moyen_paiement": moyen_paiement_affiche,
                "original_payment": original_payment_affiche,
                "original_moyen_paiement": _("NFC"),
                "deposit_is_present": False,
                "total": total_centimes / 100,
                "state": state,
                "nouveau_solde": nouveau_solde_euros,
                "card_name": carte1.tag_id,
                "uuid_transaction": str(uuid_transaction),
                "uuid_vente": _uuid_de_la_vente_du_paiement(uuid_transaction),
                "uuid_pv": str(point_de_vente.uuid),
                "soldes_apres_paiement": soldes_apres_paiement,
                "cartes_apres_paiement": cartes_apres_paiement,
                "avertissements_adhesion": adherent["avertissements"] if adherent else [],
                "produits_stock_negatif": produits_stock_negatif,
            }
            return render(
                request,
                "laboutik/partial/hx_return_payment_success.html",
                context_succes,
            )

        # Moyen de complément non reconnu
        # / Unrecognized complement method
        context_erreur = {
            "action": "initUrlAddition();",
            "msg_type": "warning",
            "msg_content": _("Moyen de complément non reconnu"),
            "selector_bt_retour": "#messages",
        }
        return render(
            request, "laboutik/partial/hx_messages.html", context_erreur, status=400
        )

    @action(
        detail=False,
        methods=["get"],
        url_path="verifier_carte",
        url_name="verifier_carte",
    )
    def verifier_carte(self, request):
        """
        GET /laboutik/paiement/verifier_carte/
        Affiche le partial d'attente de lecture NFC (pour vérification de solde).
        Displays the NFC read waiting partial (for balance check).
        """
        return render(request, "laboutik/partial/hx_check_card.html", {})

    @action(
        detail=False, methods=["post"], url_path="retour_carte", url_name="retour_carte"
    )
    def retour_carte(self, request):
        """
        POST /laboutik/paiement/retour_carte/
        Reçoit le tag NFC scanné et retourne le feedback de la carte :
        solde réel (fedow_core), type (fédérée/anonyme), adhésions actives.
        Receives the scanned NFC tag and returns card feedback:
        real balance (fedow_core), type (federated/anonymous), active memberships.
        """
        state = _construire_state(user=request.user)
        tag_id_scanne = request.POST.get("tag_id", "").strip().upper()

        # 1. Chercher la carte par tag_id
        # 1. Find the card by tag_id
        # Une carte inconnue en local est demandée à l'ancien Fedow (hors atomic).
        # / A card unknown locally is fetched from the old Fedow (outside atomic).
        message_d_erreur = None
        try:
            carte = trouver_ou_rapatrier_la_carte(tag_id_scanne)
        except CarteCashless.DoesNotExist:
            message_d_erreur = _("Carte inconnue")
        except (FedowInjoignable, CarteDUnLieuNonMigre) as refus_de_la_carte:
            message_d_erreur = refus_de_la_carte.message_pour_l_ecran

        if message_d_erreur is not None:
            context = {
                "card": {"email": None},
                "total_monnaie": 0,
                "tokens": [],
                "adhesions": [],
                "tag_id": tag_id_scanne,
                "background": "--error",
                "state": state,
                "erreur": message_d_erreur,
            }
            return render(request, "laboutik/partial/hx_card_feedback.html", context)

        # 2. + 3. Solde complet de la carte : monnaies locales (fedow_core) + FED réseau (Fedow).
        #    Le helper lit les locaux en base et le FED frais sur le Fedow distant (si carte liée).
        # 2. + 3. Card full balance: local currencies (fedow_core) + FED network (Fedow).
        solde = obtenir_solde_complet_carte(carte)
        tokens = solde["tokens_locaux"]

        # 4. Adhésions actives (si user connu)
        # 4. Active memberships (if user known)
        adhesions = _adhesions_actives_de_la_carte(carte)

        # 5. Couleur de fond selon le type de carte
        # 5. Background color based on card type
        email_carte = carte.user.email if carte.user else None
        prenom_carte = carte.user.first_name if carte.user else None
        couleur_fond = "--success" if email_carte else "--warning"

        # 6. Zone « Recharger » : les produits de recharge du point de vente courant.
        #    uuid_pv vient de #addition-form (hx-include sur #form-check-nfc, voir
        #    hx_check_card.html). Le responsable vient de la session.
        #    La zone ne s'affiche que si le responsable est en mode recharge,
        #    et seulement avec un PV valide.
        # 6. "Top up" zone: the current POS top-up products. uuid_pv comes from
        #    #addition-form, the manager from the session. Shown only if the
        #    manager is in top-up mode, and only with a valid POS.
        la_recharge_est_permise = _le_responsable_peut_recharger(request)

        point_de_vente_courant = None
        uuid_pv_recu = request.POST.get("uuid_pv", "").strip()
        if uuid_pv_recu and la_recharge_est_permise:
            try:
                point_de_vente_courant = PointDeVente.objects.get(uuid=uuid_pv_recu)
            except (PointDeVente.DoesNotExist, ValueError, DjangoValidationError):
                point_de_vente_courant = None
        contexte_recharge = _construire_contexte_recharge(carte, point_de_vente_courant)

        context = {
            "card": {"email": email_carte, "first_name": prenom_carte},
            "total_monnaie": solde["total_centimes"] / 100,
            "tokens": tokens,
            "fed_euros": solde["fed_centimes"] / 100,
            "fed_disponible": solde["fed_disponible"],
            "adhesions": adhesions,
            "tag_id": tag_id_scanne,
            "numero_imprime": carte.number,
            "background": couleur_fond,
            "state": state,
            "recharge": contexte_recharge,
            "currency_data": CURRENCY_DATA,
        }
        return render(request, "laboutik/partial/hx_card_feedback.html", context)

    @action(
        detail=False,
        methods=["post"],
        url_path="recharge_carte",
        url_name="recharge_carte",
    )
    def recharge_carte(self, request):
        """
        POST /laboutik/paiement/recharge_carte/
        Renvoie la zone « Recharger » de la popup check carte, a l'etape demandee.
        / Returns the "Top up" zone of the card check popup, at the requested step.

        LOCALISATION : laboutik/views.py

        FLUX :
        1. hx_card_feedback.html inclut hx_card_recharge.html (etape 1 : quoi)
        2. Chaque tuile / bouton de la zone fait un hx-post ici avec :
           tag_id, uuid_pv, produit, prix (tarif libre), montant (montant libre
           en euros), ajouts (uuids des tarifs appuyes, separes par des virgules),
           valider_le_cumul ("1" quand on appuie sur le cumul)
        3. On recalcule la zone avec _construire_contexte_recharge()
        4. Le partial remplace #card-recharge-zone (outerHTML)
        La recharge elle-meme part ensuite vers payer() (RE) ou
        identifier_client() (RC / TM) : rien n'est ecrit en base ici.

        POST et non GET : le tag de la carte du client ne doit jamais passer dans
        une URL (journaux d'acces du serveur et du proxy, Sentry).
        Le droit de recharger (case « Mode recharge » du responsable) est verifie
        a CHAQUE appel : la zone montre le solde de la carte du client.
        / POST, not GET: the client card tag must never be in a URL (access logs,
          Sentry). The top-up right is checked on EVERY call.
        """
        if not _le_responsable_peut_recharger(request):
            raise PermissionDenied(_("Vous n'avez pas le droit de recharger une carte."))

        tag_id_de_la_carte = request.POST.get("tag_id", "").strip().upper()
        uuid_pv_recu = request.POST.get("uuid_pv", "").strip()
        uuid_produit_choisi = request.POST.get("produit", "").strip()
        uuid_prix_choisi = request.POST.get("prix", "").strip()
        valider_le_cumul = request.POST.get("valider_le_cumul", "") == "1"

        # Les appuis sur « +1 », « +5 », « +10 », separes par des virgules.
        # / The "+1 / +5 / +10" taps, comma separated.
        uuids_des_ajouts = []
        for morceau in request.POST.get("ajouts", "").split(","):
            uuid_nettoye = morceau.strip()
            if uuid_nettoye:
                uuids_des_ajouts.append(uuid_nettoye)

        carte = get_object_or_404(CarteCashless, tag_id=tag_id_de_la_carte)

        point_de_vente_courant = None
        if uuid_pv_recu:
            try:
                point_de_vente_courant = PointDeVente.objects.get(uuid=uuid_pv_recu)
            except (PointDeVente.DoesNotExist, ValueError, DjangoValidationError):
                point_de_vente_courant = None

        # Premier passage : on construit sans montant libre pour connaitre le tarif choisi
        # / First pass without free amount, to know the chosen price
        contexte_recharge = _construire_contexte_recharge(
            carte,
            point_de_vente_courant,
            uuid_produit_choisi=uuid_produit_choisi,
            uuid_prix_choisi=uuid_prix_choisi,
            uuids_des_ajouts=uuids_des_ajouts,
            valider_le_cumul=valider_le_cumul,
        )

        # Montant libre envoye : on le valide (serializer), minimum = prix de base du tarif
        # / Free amount sent: validate it (serializer), minimum = base price
        montant_libre_envoye = "montant" in request.POST
        tarif_choisi = contexte_recharge["tarif_choisi"]
        if montant_libre_envoye and tarif_choisi and tarif_choisi["est_libre"]:
            minimum_centimes = int(round(tarif_choisi["minimum_euros"] * 100))
            serializer_montant = RechargeMontantLibreSerializer(
                data={"montant": request.POST.get("montant", "")},
                context={"minimum_centimes": minimum_centimes},
            )
            if serializer_montant.is_valid():
                contexte_recharge = _construire_contexte_recharge(
                    carte,
                    point_de_vente_courant,
                    uuid_produit_choisi=uuid_produit_choisi,
                    uuid_prix_choisi=uuid_prix_choisi,
                    montant_libre_saisi=serializer_montant.validated_data["montant"],
                )
            else:
                contexte_recharge["erreur_montant"] = serializer_montant.errors["montant"][0]
                contexte_recharge["montant_saisi"] = request.POST.get("montant", "")

        return render(
            request,
            "laboutik/partial/hx_card_recharge.html",
            {"recharge": contexte_recharge, "currency_data": CURRENCY_DATA},
        )

    @action(
        detail=False,
        methods=["get"],
        url_path="vider_carte/overlay",
        url_name="vider_carte_overlay",
    )
    def vider_carte_overlay(self, request):
        """
        GET /laboutik/paiement/vider_carte/overlay/
        Rend l'overlay de scan NFC pour vider carte.
        / Renders the NFC scan overlay for card refund.
        """
        uuid_pv = request.GET.get("uuid_pv", "")

        pv = None
        if uuid_pv:
            pv = PointDeVente.objects.filter(uuid=uuid_pv).first()

        # Contexte minimal : le point de vente. Le responsable est dans la session.
        # / Minimal context: the POS. The manager lives in the session.
        contexte = {
            "pv": pv,
        }
        return render(
            request,
            "laboutik/partial/hx_vider_carte_overlay.html",
            contexte,
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="vider_carte/preview",
        url_name="vider_carte_preview",
    )
    def vider_carte_preview(self, request):
        """
        POST /laboutik/paiement/vider_carte/preview/
        Montre ce que le vidage reprendra, séparé par Fedow, et l'argent à rendre.
        Rien n'est débité, ni en local ni sur l'ancien Fedow.
        / Shows what the emptying will take back, split by Fedow, and the cash to give
        back. Nothing is debited.

        FLUX :
        1. Gardes (carte primaire scannée, carte inconnue).
        2. Fedow local : les jetons que `WalletService.rembourser_en_especes` reprendra
           (monnaie locale et jetons cadeau du lieu, monnaie fédérée), lus en base.
        3. Ancien Fedow : `_lire_la_carte_sur_l_ancien_fedow` (lecture seule).
        4. Refus seulement si la vidange refuserait aussi : rien à reprendre nulle part,
           carte inconnue de l'ancien Fedow (ou lieu non relié), ancien Fedow joignable.
           Une carte vide partout mais connue de l'ancien Fedow s'accepte : « vider et
           délier » la délie des deux côtés.
        / Refused only when the emptying would refuse too.
        """
        from django.db.models import Q
        from fedow_core.models import Token

        tag_id = request.POST.get("tag_id", "").strip().upper()
        uuid_pv = request.POST.get("uuid_pv", "")

        # Choix deja fait dans la popup retour carte (hx_card_feedback.html) :
        # « cloturer » (carte reinitialisee) ou « vider » (le client garde sa carte).
        # Toute autre valeur, ou rien (tuile « Vider carte ») : on propose les deux choix.
        # / Choice made in the card feedback popup, otherwise both choices are offered.
        action_carte = request.POST.get("action_carte", "").strip()
        if action_carte not in ("cloturer", "vider"):
            action_carte = ""

        # Protection self-refund : on ne vide pas la carte qui signe le vidage.
        # / Self-refund guard: never empty the card that signs the emptying.
        if tag_id and tag_id == _tag_de_la_carte_qui_signe(request):
            return _render_erreur_toast(
                request,
                _("Ne peut pas vider une carte primaire."),
            )

        try:
            carte = trouver_ou_rapatrier_la_carte(tag_id)
        except CarteCashless.DoesNotExist:
            return _render_erreur_toast(request, _("Carte client inconnue."))
        except (FedowInjoignable, CarteDUnLieuNonMigre) as refus_de_la_carte:
            return _render_erreur_toast(request, refus_de_la_carte.message_pour_l_ecran)

        # 2. Fedow local : même portefeuille et même filtre que le vidage
        # (fedow_core/services.py, `rembourser_en_especes`). On ne crée pas de
        # portefeuille : une carte sans portefeuille n'a aucun jeton local.
        # / Local Fedow: same wallet and filter as the emptying. No wallet is created.
        portefeuille_de_la_carte = None
        if carte.user is not None and carte.user.wallet is not None:
            portefeuille_de_la_carte = carte.user.wallet
        elif carte.wallet_ephemere is not None:
            portefeuille_de_la_carte = carte.wallet_ephemere

        jetons_locaux = []
        if portefeuille_de_la_carte is not None:
            jetons_locaux = list(
                Token.objects.filter(
                    wallet=portefeuille_de_la_carte,
                    value__gt=0,
                )
                .filter(
                    Q(asset__category=Asset.TLF, asset__tenant_origin=connection.tenant)
                    | Q(asset__category=Asset.TNF, asset__tenant_origin=connection.tenant)
                    | Q(asset__category=Asset.FED)
                )
                .select_related("asset")
                .order_by("asset__category", "asset__name")
            )

        lignes_fedow_local = []
        for jeton_local in jetons_locaux:
            lignes_fedow_local.append(
                _ligne_de_vidage(
                    jeton_local.asset.name,
                    jeton_local.value,
                    jeton_local.asset.category,
                    jeton_local.asset.currency_code,
                )
            )

        # 3. Ancien Fedow, en lecture seule.
        # / Old Fedow, read only.
        carte_sur_l_ancien_fedow = _lire_la_carte_sur_l_ancien_fedow(carte)
        lignes_ancien_fedow = []
        for jeton_distant in carte_sur_l_ancien_fedow.jetons:
            lignes_ancien_fedow.append(
                _ligne_de_vidage(
                    jeton_distant["asset_name"],
                    jeton_distant["value"],
                    jeton_distant["asset_category"],
                    jeton_distant["asset"].get("currency_code") or "",
                )
            )

        # 4. Refus seulement si la vidange refuserait aussi.
        # / Refused only when the emptying would refuse too.
        il_y_a_quelque_chose_a_reprendre = bool(lignes_fedow_local or lignes_ancien_fedow)
        carte_connue_de_l_ancien_fedow = carte_sur_l_ancien_fedow.statut == "connue"
        ancien_fedow_injoignable = carte_sur_l_ancien_fedow.statut == "injoignable"
        if (
            not il_y_a_quelque_chose_a_reprendre
            and not carte_connue_de_l_ancien_fedow
            and not ancien_fedow_injoignable
        ):
            return _render_erreur_toast(
                request,
                _("Aucun solde remboursable sur cette carte."),
            )

        argent_a_rendre_en_centimes = 0
        for ligne in lignes_fedow_local + lignes_ancien_fedow:
            if ligne.est_de_l_argent_rendu:
                argent_a_rendre_en_centimes += ligne.montant_centimes

        contexte = {
            "carte": carte,
            "lignes_fedow_local": lignes_fedow_local,
            "lignes_ancien_fedow": lignes_ancien_fedow,
            "ancien_fedow_injoignable": ancien_fedow_injoignable,
            "il_y_a_quelque_chose_a_reprendre": il_y_a_quelque_chose_a_reprendre,
            "total_centimes": argent_a_rendre_en_centimes,
            "tag_id": tag_id,
            "uuid_pv": uuid_pv,
            "action_carte": action_carte,
        }
        return render(
            request,
            "laboutik/partial/hx_vider_carte_confirm.html",
            contexte,
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="vider_carte",
        url_name="vider_carte",
    )
    def vider_carte(self, request):
        """
        POST /laboutik/paiement/vider_carte/
        Vide la carte du client sur les DEUX Fedow, et écrit la vente du vidage.
        Renvoie l'ecran de succes ou un toast d'erreur.
        / Empties the customer card on BOTH Fedow servers and writes the sale.
        Returns the success screen or an error toast.

        FLUX :
        1. Gardes (carte client, carte primaire, point de vente).
        2. Ancien Fedow, hors transaction : `_vider_la_carte_sur_l_ancien_fedow`.
           Échec → rien n'est fait, toast d'erreur. Vidé là-bas mais réponse
           illisible → rien n'est écrit en local, toast qui dit la vérité (vidée sur
           l'ancien Fedow, pas en local, incident enregistré).
        3. Un seul `atomic` : `WalletService.rembourser_en_especes` (Fedow local et
           lignes « Refund » des deux Fedow), `_ecrire_la_vente_du_vidage`, puis
           `encaisser_vente` EN DERNIER. Échec après un vidage distant → journal
           INCIDENT, toast d'erreur.
        La vidange se fait dès qu'un des deux Fedow a quelque chose à reprendre.
        / Old Fedow first (failure: nothing done), then one atomic block for the local
        emptying, the sale and its settlement (failure after a remote emptying: INCIDENT).
        """
        from fedow_core.exceptions import NoEligibleTokens

        serializer = ViderCarteSerializer(data=request.POST)
        serializer.is_valid(raise_exception=True)

        tag_id_client = serializer.validated_data["tag_id"]
        uuid_pv = serializer.validated_data["uuid_pv"]
        vider_carte_flag = serializer.validated_data["vider_carte"]
        action_carte = serializer.validated_data["action_carte"]

        # Quand le choix vient de la popup retour carte, c'est lui qui decide :
        # « cloturer » reinitialise la carte, « vider » la laisse au client.
        # / A choice from the card popup decides: "cloturer" resets, "vider" keeps.
        if action_carte == "cloturer":
            vider_carte_flag = True
        elif action_carte == "vider":
            vider_carte_flag = False

        # La carte qui signe le vidage sur l'ancien Fedow (voir _carte_qui_signe).
        # / The card that signs the emptying on the old Fedow.
        carte_qui_signe = _carte_qui_signe(request)
        tag_de_la_carte_qui_signe = ""
        if carte_qui_signe is not None:
            tag_de_la_carte_qui_signe = carte_qui_signe.tag_id

        # Protection self-refund (meme check qu'en preview).
        # / Self-refund protection (same check as preview).
        if tag_id_client == tag_de_la_carte_qui_signe:
            return _render_erreur_toast(
                request,
                _("Ne peut pas vider une carte primaire."),
            )

        try:
            carte_client = trouver_ou_rapatrier_la_carte(tag_id_client)
        except CarteCashless.DoesNotExist:
            return _render_erreur_toast(request, _("Carte client inconnue."))
        except (FedowInjoignable, CarteDUnLieuNonMigre) as refus_de_la_carte:
            return _render_erreur_toast(request, refus_de_la_carte.message_pour_l_ecran)

        pv = PointDeVente.objects.filter(uuid=uuid_pv).first()
        if pv is None:
            return _render_erreur_toast(request, _("PV introuvable."))

        # Controle d'acces : le responsable de la caisse doit avoir acces a ce PV.
        # / Access control: the register manager must have access to this POS.
        responsable = responsable_de_la_session(request)
        le_responsable_a_acces_au_pv = responsable.points_de_vente.filter(
            pk=pv.pk
        ).exists()
        if not le_responsable_a_acces_au_pv:
            return _render_erreur_toast(
                request,
                _("Ce responsable de caisse n'a pas accès à ce point de vente."),
            )

        receiver_wallet = WalletService.get_or_create_wallet_tenant(connection.tenant)

        # 1. L'ancien Fedow d'abord, HORS de la transaction de base (appel réseau,
        # il ne s'annule pas). S'il échoue, rien n'est fait.
        # / 1. The old Fedow first, OUTSIDE the database transaction. If it fails,
        # nothing is done.
        try:
            reponse_de_l_ancien_fedow = _vider_la_carte_sur_l_ancien_fedow(
                carte_client,
                tag_de_la_carte_qui_signe,
                vider_carte_flag,
            )
        except CarteVideeSurLAncienFedowReponseIllisible:
            # La carte EST vidée sur l'ancien Fedow : « réessayez » serait faux. Le
            # helper a déjà journalisé l'INCIDENT. Rien n'est écrit en local.
            # / The card IS emptied on the old Fedow: "retry" would be false. The
            # helper already logged the INCIDENT. Nothing is written locally.
            return _render_erreur_toast(
                request,
                _(
                    "La carte est vidée sur l'ancien Fedow, mais pas en local. "
                    "Incident enregistré : prévenez un responsable."
                ),
            )
        except Exception as erreur_ancien_fedow:
            logger.warning(
                f"Vidage de la carte {carte_courte(carte_client.tag_id)} sur l'ancien Fedow échoué, "
                f"rien n'est fait : {erreur_ancien_fedow}"
            )
            return _render_erreur_toast(
                request,
                _("L'ancien Fedow n'a pas pu vider la carte. Rien n'a été fait : réessayez."),
            )

        # None : la carte n'a pas été envoyée à l'ancien Fedow (lieu non relié, carte
        # inconnue là-bas). Sinon, `card/refund` a réussi (REFUND ou VOID).
        # / None: the card was not sent to the old Fedow. Otherwise card/refund succeeded.
        carte_videe_sur_l_ancien_fedow = reponse_de_l_ancien_fedow is not None
        transactions_de_l_ancien_fedow = []
        if carte_videe_sur_l_ancien_fedow:
            transactions_de_l_ancien_fedow = reponse_de_l_ancien_fedow

        # Argent repris sur l'ancien Fedow (monnaie locale du lieu, monnaie fédérée).
        # Les jetons cadeau sont repris sans argent.
        # / Money taken back on the old Fedow. Gift tokens carry no money.
        total_tlf_ancien_fedow = 0
        total_fed_ancien_fedow = 0
        uuids_des_transactions_de_l_ancien_fedow = []
        for transaction_distante in transactions_de_l_ancien_fedow:
            uuids_des_transactions_de_l_ancien_fedow.append(str(transaction_distante["uuid"]))
            if transaction_distante["categorie"] == "TLF":
                total_tlf_ancien_fedow += transaction_distante["montant"]
            elif transaction_distante["categorie"] == "FED":
                total_fed_ancien_fedow += transaction_distante["montant"]
        ancien_fedow_a_repris_des_jetons = len(transactions_de_l_ancien_fedow) > 0

        # Le journal d'incident, préparé AVANT le bloc atomic : l'ancien Fedow est déjà
        # vidé (ou la carte déliée). Si le vidage local échoue, ce message permet de
        # régulariser à la main (montant, carte, uuid de chaque transaction distante).
        # / The incident log, prepared BEFORE the atomic block: the old Fedow is already
        # emptied (or the card unlinked). If the local emptying fails: manual fix.
        message_d_incident_ancien_fedow = ""
        if carte_videe_sur_l_ancien_fedow:
            message_d_incident_ancien_fedow = (
                f"INCIDENT ancien Fedow vidé sans vidage local (atomic local échoué) — "
                f"carte={carte_courte(carte_client.tag_id)} "
                f"montant_argent={total_tlf_ancien_fedow + total_fed_ancien_fedow} "
                f"transactions_ancien_fedow="
                f"{', '.join(uuids_des_transactions_de_l_ancien_fedow)} : "
                f"régularisation manuelle requise."
            )

        # Le titulaire de la carte, lu AVANT le vidage : « vider et délier » le retire.
        # / The card holder, read BEFORE the emptying: "empty and unlink" removes it.
        client_de_la_vente = carte_client.user

        # 2. Un seul bloc atomic : vidage local, vente du vidage, encaissement EN DERNIER.
        # / 2. One atomic block: local emptying, sale, settlement LAST.
        try:
            with db_transaction.atomic():
                resultat = WalletService.rembourser_en_especes(
                    carte=carte_client,
                    tenant=connection.tenant,
                    receiver_wallet=receiver_wallet,
                    ip=request.META.get("REMOTE_ADDR", "0.0.0.0"),
                    vider_carte=vider_carte_flag,
                    primary_card=carte_qui_signe,
                    ancien_fedow_a_repris_des_jetons=ancien_fedow_a_repris_des_jetons,
                    carte_videe_sur_l_ancien_fedow=carte_videe_sur_l_ancien_fedow,
                )
                vente_du_vidage = _ecrire_la_vente_du_vidage(
                    request,
                    pv,
                    carte_client,
                    client_de_la_vente,
                    resultat["transactions"],
                    transactions_de_l_ancien_fedow,
                )
                if vente_du_vidage is not None:
                    encaisser_et_valider(vente_du_vidage)
        except NoEligibleTokens:
            # Rien à reprendre, ni en local ni sur l'ancien Fedow.
            # / Nothing to take back, locally or on the old Fedow.
            return _render_erreur_toast(
                request,
                _("Aucun solde remboursable (solde a pu changer)."),
            )
        except Exception:
            # Sans vidage distant, l'erreur remonte comme avant. Après un vidage
            # distant, la carte est vidée là-bas sans trace locale : INCIDENT
            # journalisé, écran d'erreur.
            # / Without a remote emptying, the error is raised as before. After one:
            # INCIDENT logged, error screen.
            if not carte_videe_sur_l_ancien_fedow:
                raise
            logger.exception(message_d_incident_ancien_fedow)
            return _render_erreur_toast(
                request,
                _(
                    "La carte est vidée sur l'ancien Fedow, mais pas en local. "
                    "Incident enregistré : prévenez un responsable."
                ),
            )

        argent_rendu_ancien_fedow = total_tlf_ancien_fedow + total_fed_ancien_fedow

        # Le détail séparé par Fedow, une ligne par monnaie reprise, pour l'écran.
        # / The detail split by Fedow, one line per currency, for the screen.
        lignes_fedow_local = []
        for transaction_locale in resultat["transactions"]:
            lignes_fedow_local.append(
                _ligne_de_vidage(
                    transaction_locale.asset.name,
                    transaction_locale.amount,
                    transaction_locale.asset.category,
                    transaction_locale.asset.currency_code,
                )
            )
        lignes_ancien_fedow = []
        for transaction_distante in transactions_de_l_ancien_fedow:
            lignes_ancien_fedow.append(
                _ligne_de_vidage(
                    transaction_distante["nom"],
                    transaction_distante["montant"],
                    transaction_distante["categorie"],
                    transaction_distante["code_monnaie"],
                )
            )

        # Numero imprime sur la carte, en deux blocs de 4 : « 1234 ABCD ».
        # / Number printed on the card, in two blocks of 4.
        numero_carte = f"{carte_client.number[:4]} {carte_client.number[4:]}"

        # Nouveau solde (écran final A « vider », la carte reste au client) : ce qui
        # reste RÉELLEMENT sur la carte après le vidage, une ligne par monnaie et par
        # Fedow. Deux monnaies différentes ne sont jamais additionnées.
        # - Fedow local : les jetons positifs du portefeuille de la carte, relus en base.
        #   On ne crée pas de portefeuille : une carte sans portefeuille n'a aucun jeton.
        # - Ancien Fedow : la carte est relue sur le serveur, APRÈS le vidage. S'il ne
        #   répond pas, aucun chiffre n'est affiché : l'écran dit qu'il ne répond pas.
        # Inutile après une clôture (la carte n'a plus de portefeuille) et sur l'écran
        # B (tuile « Vider carte ») : il n'affiche pas de nouveau solde.
        # / New balance (final screen A "vider"): what REALLY remains on the card, one
        # line per currency and per Fedow. Old Fedow unreachable: no figure shown.
        lignes_du_nouveau_solde_fedow_local = []
        lignes_du_nouveau_solde_ancien_fedow = []
        nouveau_solde_ancien_fedow_injoignable = False
        if action_carte == "vider":
            portefeuille_apres_le_vidage = None
            if carte_client.user is not None and carte_client.user.wallet is not None:
                portefeuille_apres_le_vidage = carte_client.user.wallet
            elif carte_client.wallet_ephemere is not None:
                portefeuille_apres_le_vidage = carte_client.wallet_ephemere
            if portefeuille_apres_le_vidage is not None:
                jetons_restants = (
                    WalletService.obtenir_tous_les_soldes(portefeuille_apres_le_vidage)
                    .filter(value__gt=0)
                    .order_by("asset__category", "asset__name")
                )
                for jeton_restant in jetons_restants:
                    lignes_du_nouveau_solde_fedow_local.append(
                        _ligne_de_vidage(
                            jeton_restant.asset.name,
                            jeton_restant.value,
                            jeton_restant.asset.category,
                            jeton_restant.asset.currency_code,
                        )
                    )

            soldes_restants_sur_l_ancien_fedow = (
                _lire_les_soldes_restants_sur_l_ancien_fedow(carte_client)
            )
            if soldes_restants_sur_l_ancien_fedow.statut == "injoignable":
                nouveau_solde_ancien_fedow_injoignable = True
            lignes_du_nouveau_solde_ancien_fedow = soldes_restants_sur_l_ancien_fedow.lignes

        # « Carte vide » : rien sur le Fedow local ET rien sur l'ancien Fedow, qui a
        # répondu. Un ancien Fedow muet ne permet pas de le dire.
        # / "Empty card": nothing on either Fedow, and the old Fedow answered.
        nouveau_solde_carte_vide = (
            not lignes_du_nouveau_solde_fedow_local
            and not lignes_du_nouveau_solde_ancien_fedow
            and not nouveau_solde_ancien_fedow_injoignable
        )

        contexte = {
            # Argent à rendre au client : les deux Fedow.
            # / Money to hand back: both Fedow servers.
            "total_centimes": resultat["total_centimes"] + argent_rendu_ancien_fedow,
            "total_tlf_centimes": resultat["total_tlf_centimes"] + total_tlf_ancien_fedow,
            "total_fed_centimes": resultat["total_fed_centimes"] + total_fed_ancien_fedow,
            "transaction_uuids": [str(tx.uuid) for tx in resultat["transactions"]],
            "uuid_pv": uuid_pv,
            "vider_carte": vider_carte_flag,
            # Le détail séparé par Fedow, pour l'écran et le reçu détaillés. Le reçu
            # ne reçoit que des uuid : il relit chaque transaction.
            # / The detail split by Fedow. The receipt only gets uuids: it re-reads.
            "transactions_fedow_local": resultat["transactions"],
            "transactions_ancien_fedow": transactions_de_l_ancien_fedow,
            "lignes_fedow_local": lignes_fedow_local,
            "lignes_ancien_fedow": lignes_ancien_fedow,
            "transaction_uuids_ancien_fedow": uuids_des_transactions_de_l_ancien_fedow,
            # L'écran final A (choix fait dans la popup retour carte) : le choix, le
            # numéro imprimé sur la carte, le nouveau solde réel par monnaie et par
            # Fedow (hx_vider_carte_success.html, partie A « vider »).
            # / Final screen A: the choice, the printed number, the real new balance
            # per currency and per Fedow.
            "action_carte": action_carte,
            "numero_carte": numero_carte,
            "lignes_du_nouveau_solde_fedow_local": lignes_du_nouveau_solde_fedow_local,
            "lignes_du_nouveau_solde_ancien_fedow": lignes_du_nouveau_solde_ancien_fedow,
            "nouveau_solde_ancien_fedow_injoignable": nouveau_solde_ancien_fedow_injoignable,
            "nouveau_solde_carte_vide": nouveau_solde_carte_vide,
        }
        return render(
            request,
            "laboutik/partial/hx_vider_carte_success.html",
            contexte,
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="vider_carte/imprimer_recu",
        url_name="vider_carte_imprimer_recu",
    )
    def vider_carte_imprimer_recu(self, request):
        """
        POST /laboutik/paiement/vider_carte/imprimer_recu/
        Imprime le reçu d'un vidage de carte, séparé par Fedow et détaillé.
        / Prints a card-emptying receipt, split by Fedow and detailed.

        FLUX :
        1. Reçoit des uuid seulement : `transaction_uuids` (Fedow local) et
           `transaction_uuids_ancien_fedow` (ancien Fedow). Jamais de montant.
        2. Fedow local : les transactions de remboursement relues en base.
        3. Ancien Fedow : `_relire_les_transactions_de_l_ancien_fedow`. S'il ne répond
           pas, l'impression est refusée : jamais de reçu partiel.
        4. `formatter_recu_vider_carte`, puis l'impression Celery.
        / Only uuids are posted; every transaction is re-read. Old Fedow unreachable:
        printing refused, never a partial receipt.
        """
        transaction_uuids = request.POST.getlist("transaction_uuids")
        transaction_uuids_ancien_fedow = request.POST.getlist(
            "transaction_uuids_ancien_fedow"
        )
        uuid_pv = request.POST.get("uuid_pv", "")

        aucune_transaction_postee = not transaction_uuids and not transaction_uuids_ancien_fedow
        if aucune_transaction_postee or not uuid_pv:
            return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Parametres manquants."),
                },
            )

        printer_de_ce_terminal = imprimante_du_terminal(request.user)
        if printer_de_ce_terminal is None:
            return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Pas d'imprimante configurée sur ce terminal."),
                },
            )

        transactions_locales = list(
            Transaction.objects.filter(
                uuid__in=transaction_uuids,
                action=Transaction.REFUND,
            ).select_related("asset")
        )

        try:
            transactions_ancien_fedow = _relire_les_transactions_de_l_ancien_fedow(
                transaction_uuids_ancien_fedow
            )
        except Exception as erreur_ancien_fedow:
            logger.warning(
                f"Reçu de vidage non imprimé : l'ancien Fedow n'a pas pu relire les "
                f"transactions : {erreur_ancien_fedow}"
            )
            return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                {
                    "msg_type": "warning",
                    "msg_content": _(
                        "L'ancien Fedow ne répond pas : le reçu n'est pas imprimé. "
                        "Réessayez plus tard."
                    ),
                },
            )

        from laboutik.printing.formatters import formatter_recu_vider_carte
        from laboutik.printing.tasks import imprimer_async

        recu_data = formatter_recu_vider_carte(
            transactions_locales,
            transactions_ancien_fedow,
        )
        imprimer_async.delay(
            str(printer_de_ce_terminal.pk),
            recu_data,
            connection.schema_name,
        )
        return render(
            request,
            "laboutik/partial/hx_print_feedback.html",
            {
                "msg_type": "success",
                "msg_content": _("Reçu imprimé"),
            },
        )

    # ------------------------------------------------------------------ #
    #  Impression ticket de vente (bouton sur l'ecran de succes)           #
    #  Sale receipt printing (button on the success screen)                #
    # ------------------------------------------------------------------ #

    @action(
        detail=False,
        methods=["post"],
        url_path="imprimer_ticket",
        url_name="imprimer_ticket",
    )
    def imprimer_ticket(self, request):
        """
        POST /laboutik/paiement/imprimer_ticket/
        Imprime (ou re-imprime) le ticket d'une VENTE.
        / Prints (or reprints) the receipt of a SALE.

        LOCALISATION : laboutik/views.py

        FLUX :
        1. La vente : `uuid_vente` (bouton « Ré-imprimer » du detail d'une vente,
           bouton « Imprimer » de l'ecran de fin de paiement). Seule une vente ou un
           avoir regle, fait sur un point de vente, s'imprime
           (`vente_imprimable_a_la_caisse`).
        2. L'imprimante du terminal qui demande (`imprimante_du_terminal`).
        3. Le ticket : `formatter_ticket_vente(vente, operateur)`.
        4. L'impression part en tache Celery. Le journal des impressions compte les
           impressions de la VENTE (`impression_meta["uuid_transaction"]` = uuid de
           la vente, laboutik/printing/tasks.py) : la deuxieme est un DUPLICATA.
        5. Retourne un partial HTML de confirmation.
        / The sale, the terminal's printer, the receipt, the print task; the print
          log counts the SALE's prints: the second one is a DUPLICATE.
        """
        contexte_donnees_manquantes = {
            "msg_type": "warning",
            "msg_content": _("Donnees manquantes pour l'impression"),
        }

        vente = None
        uuid_de_la_vente_recu = request.POST.get("uuid_vente", "")
        try:
            vente = (
                Vente.objects.select_related("point_de_vente")
                .prefetch_related("reglements")
                .filter(uuid=uuid_module.UUID(uuid_de_la_vente_recu))
                .first()
            )
        except ValueError:
            vente = None

        if vente is None or not vente_imprimable_a_la_caisse(vente):
            return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                contexte_donnees_manquantes,
            )

        printer_de_ce_terminal = imprimante_du_terminal(request.user)
        if printer_de_ce_terminal is None:
            return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                {
                    "msg_type": "warning",
                    "msg_content": _(
                        "Aucune imprimante configurée pour ce terminal"
                    ),
                },
            )

        # Construire le ticket et lancer l'impression async
        # / Build the ticket and launch async printing
        from laboutik.printing.formatters import formatter_ticket_vente
        from laboutik.printing.tasks import imprimer_async

        # Operateur = le responsable de la caisse (sinon l'admin connecte)
        # / Operator = the register manager (else the logged-in admin)
        operateur = _operateur_de_la_caisse(request)

        ticket_data = formatter_ticket_vente(vente, operateur)

        # Les metadonnees d'impression pour la tracabilite (LNE exigence 9). Le
        # champ `uuid_transaction` du journal recoit l'uuid de la VENTE : les
        # impressions se comptent par vente.
        # / Print metadata (LNE req. 9); the log's uuid_transaction gets the SALE uuid.
        ticket_data["impression_meta"] = {
            "uuid_transaction": str(vente.uuid),
            "cloture_uuid": None,
            "type_justificatif": "VENTE",
            "operateur_pk": str(operateur.pk) if operateur else None,
            "format_emission": "P",
        }

        imprimer_async.delay(
            str(printer_de_ce_terminal.pk),
            ticket_data,
            connection.schema_name,
        )

        # return render(request, "laboutik/partial/hx_print_confirmation.html")
        return render(
                request,
                "laboutik/partial/hx_print_feedback.html",
                {
                    "msg_type": "success",
                    "msg_content": _("Impression lancée"),
                },
            )

    # ----------------------------------------------------------------------- #
    #  Correction de moyen de paiement (conformite LNE exigence 4)             #
    #  Payment method correction (LNE compliance requirement 4)                #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["get"],
        url_path="formulaire_correction",
        url_name="formulaire_correction",
    )
    def formulaire_correction(self, request):
        """
        GET /laboutik/paiement/formulaire_correction/?ligne_uuid=...&ancien_moyen=...
        Affiche le formulaire de correction d'un moyen de paiement d'une vente.
        / Shows the correction form of one payment method of a sale.

        LOCALISATION : laboutik/views.py

        FLUX :
        1. `ligne_uuid` : une ligne de la vente, qui sert seulement a retrouver la
           vente. `ancien_moyen` : le moyen a corriger, transmis par le bouton du
           detail (un bouton par moyen).
        2. La meme regle que la route (`raison_du_refus_de_correction`) : un moyen
           que la route refuserait n'ouvre pas de formulaire.
        3. Le montant affiche est le net de ce moyen dans les reglements de la vente
           et de ses ventes CORRECTION (`montant_net_du_moyen_dans_la_vente`) : c'est
           exactement ce que la route deplacera.
        4. Le formulaire renvoie `ancien_moyen` en champ cache : la route le revérifie
           sous verrou.
        / A line of the sale (to find the sale) and the method to correct; same refusal
          rule as the route; amount = the method's net, which the route moves.
        """
        ligne_uuid = request.GET.get("ligne_uuid")
        ancien_moyen = request.GET.get("ancien_moyen", "")
        if not ligne_uuid:
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Ligne d'article introuvable"),
                },
                status=400,
            )

        # Un uuid illisible leve `ValidationError` (champ UUID de Django) : 404 aussi.
        # / An unreadable uuid raises ValidationError: 404 too.
        try:
            ligne = LigneArticle.objects.select_related("vente").get(uuid=ligne_uuid)
        except (LigneArticle.DoesNotExist, ValueError, DjangoValidationError):
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "warning",
                    "msg_content": _("Ligne d'article introuvable"),
                },
                status=404,
            )
        vente_d_origine = ligne.vente

        # La meme regle que la route : un moyen que la route refuserait n'ouvre pas
        # de formulaire (le message de refus est rendu tel quel).
        # / Same rule as the route: a method the route would refuse opens no form.
        raison_du_refus = raison_du_refus_de_correction(vente_d_origine, ancien_moyen)
        if raison_du_refus is not None:
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {"msg_type": "warning", "msg_content": raison_du_refus},
                status=400,
            )

        # Les nouveaux moyens possibles (especes, CB, cheque), sans le moyen corrige,
        # par leur nom unique.
        # / The possible new methods, without the corrected one, by their single name.
        moyens_corrigeables = []
        for moyen_corrigeable in MOYENS_CORRIGEABLES_A_LA_CAISSE:
            if moyen_corrigeable != ancien_moyen:
                moyens_corrigeables.append(
                    {
                        "code": moyen_corrigeable,
                        "label": nom_du_moyen_de_paiement(moyen_corrigeable),
                    }
                )

        # Le montant affiche est celui que la route deplacera : le net du moyen dans
        # les reglements de la vente et de ses corrections.
        # / The amount shown is what the route will move: the method's net.
        montant_que_la_correction_deplace = montant_net_du_moyen_dans_la_vente(
            vente_d_origine, ancien_moyen
        )

        context = {
            "ligne": ligne,
            "vente": vente_d_origine,
            "ancien_moyen": ancien_moyen,
            "moyens_corrigeables": moyens_corrigeables,
            "moyen_actuel_label": nom_du_moyen_de_paiement(ancien_moyen),
            "montant_du_reglement_a_la_francaise": euros_a_la_francaise(
                montant_que_la_correction_deplace
            ),
        }
        return render(
            request, "laboutik/partial/hx_corriger_moyen_paiement.html", context
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="corriger_moyen_paiement",
        url_name="corriger_moyen_paiement",
    )
    def corriger_moyen_paiement(self, request):
        """
        POST /laboutik/paiement/corriger_moyen_paiement/
        Corrige un moyen de paiement d'une vente deja encaissee (D14) : une vente
        CORRECTION liee deplace l'argent de l'ancien moyen vers le nouveau. Aucune
        ligne d'article n'est modifiee.
        / Corrects one payment method of a settled sale (D14): a linked CORRECTION
        sale moves the money from the old method to the new one. No line is changed.

        LOCALISATION : laboutik/views.py

        LES CHAMPS POSTES (`CorrectionPaiementSerializer`) :
        - `ligne_uuid` : une ligne de la vente, qui sert seulement a retrouver la vente ;
        - `ancien_moyen` : LE moyen corrige, transmis par le bouton du detail ;
        - `nouveau_moyen` : especes, CB ou cheque ;
        - `raison` : le texte libre du caissier (facultatif).

        Gardes de securite / Security guards (memes etiquettes que dans le code),
        toutes relues SOUS LE VERROU de la vente d'origine (`select_for_update`) :
        - Serializer : UUID valide, nouveau moyen dans ESP/CB/CHQ, raison, moyen
          corrige present.
        - GARDE 1 : `raison_du_refus_de_correction` — moyen especes, CB ou cheque ;
          vente reglee ; vente de la caisse ; vente pas couverte par une cloture
          journaliere ; et le moyen a encore de l'argent sur la vente (net non nul).
          Ce dernier point refuse aussi un deuxieme envoi du meme formulaire : apres
          la premiere correction, le net de l'ancien moyen vaut 0.
        - GARDE 2 : meme moyen interdit — pas de correction sans changement.
        Un refus est rendu dans la zone du formulaire de ce moyen (`HX-Retarget`), pas
        a la place du detail.

        LE MONTANT DEPLACE : le net de l'ancien moyen dans les reglements de la vente
        et de ses ventes CORRECTION (`montant_net_du_moyen_dans_la_vente`), le meme que
        le formulaire affiche. Une vente deja corrigee se corrige encore (CB → cheque
        apres especes → CB) : le net de la CB est alors le montant corrige.
        Apres la correction, le detail de la vente d'origine est re-rendu.
        / The moved amount: the old method's net, the same as the form shows. A
          corrected sale can be corrected again. The detail is re-rendered.

        VENTE DE CORRECTION (D14, CHANTIER-05-montants-entiers.md) :
        La vente d'origine est deja encaissee : elle ne change jamais. La caisse ecrit
        une vente CORRECTION, liee a la vente d'origine, sans article, avec deux
        reglements qui s'annulent : −montant a l'ancien moyen, +montant au nouveau. La
        raison du caissier est posee sur la vente CORRECTION (`Vente.raison`) avant
        l'encaissement. `encaisser_vente` vient en dernier (numero, empreinte
        chainee).
        TRACE D'AUDIT : une `CorrectionPaiement` par article de la vente (ancien et
        nouveau moyen, raison, operateur). Elle ne sert a decider de rien.
        / The settled original sale never changes. A CORRECTION sale, without items,
        two payments that cancel out, the cashier's reason; one audit trail per item.
        """
        # --- Validation des champs via serializer DRF ---
        # Le serializer valide le format UUID, les choix de moyen, et la raison.
        # Les gardes metier (GARDE 1 et 2) restent dans la vue : elles dependent de
        # l'etat en base, relu sous verrou.
        # / Field validation via DRF serializer. Business guards (1 and 2) depend on
        # database state, read under lock.
        from laboutik.serializers import CorrectionPaiementSerializer

        serializer = CorrectionPaiementSerializer(data=request.POST)
        if not serializer.is_valid():
            premiere_erreur = list(serializer.errors.values())[0][0]
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "warning",
                    "msg_content": str(premiere_erreur),
                },
                status=400,
            )

        ligne_uuid = serializer.validated_data["ligne_uuid"]
        nouveau_moyen = serializer.validated_data["nouveau_moyen"]
        raison = serializer.validated_data["raison"]
        ancien_moyen = serializer.validated_data["ancien_moyen"]

        # --- Recuperer la ligne d'article : elle donne la vente ---
        # / Get the article line: it gives the sale
        ligne_cliquee = LigneArticle.objects.filter(uuid=ligne_uuid).first()
        if ligne_cliquee is None:
            return _refus_de_correction(
                request, _("Ligne d'article introuvable"), status=404
            )

        operateur = _operateur_de_la_caisse(request)

        # --- Tout se joue sous le verrou de la vente d'origine ---
        # Deux envois du meme formulaire (double clic, deux caisses) passent l'un
        # apres l'autre : le second relit les reglements APRES la premiere
        # correction, et la garde 1 le refuse (le net de l'ancien moyen vaut 0). Les
        # gardes, la lecture des reglements et l'ecriture sont dans la meme
        # transaction.
        # / Everything happens under the original sale's lock: a second submission
        #   re-reads the payments after the first correction and is refused.
        with db_transaction.atomic():
            vente_d_origine = None
            if ligne_cliquee.vente_id is not None:
                vente_d_origine = (
                    Vente.objects.select_for_update()
                    .filter(pk=ligne_cliquee.vente_id)
                    .first()
                )

            # --- GARDE 1 : le moyen corrige et la vente ---
            # Moyen corrigeable, vente reglee, vente de la caisse, pas couverte par
            # une cloture journaliere, net du moyen non nul :
            # `raison_du_refus_de_correction`, partagee avec l'ecran du detail et le
            # formulaire.
            # / GUARD 1: shared with the detail screen and the form.
            raison_du_refus = raison_du_refus_de_correction(
                vente_d_origine, ancien_moyen
            )
            if raison_du_refus is not None:
                return _refus_de_correction(
                    request, raison_du_refus, vente_d_origine, ancien_moyen
                )

            # --- GARDE 2 : meme moyen = pas de correction ---
            # / GUARD 2: same method = no correction needed
            if ancien_moyen == nouveau_moyen:
                return _refus_de_correction(
                    request,
                    _("Le moyen de paiement est deja identique"),
                    vente_d_origine,
                    ancien_moyen,
                )

            # Le montant corrige : le net de l'ancien moyen dans les reglements de la
            # vente et de ses corrections, relu sous le verrou. La garde 1 a refuse
            # un net nul.
            # / The corrected amount: the old method's net, read under the lock.
            montant_corrige_en_centimes = montant_net_du_moyen_dans_la_vente(
                vente_d_origine, ancien_moyen
            )

            # --- Les traces d'audit : une par article de la vente ---
            # Elles gardent la raison et l'operateur. Aucune ligne n'est modifiee :
            # la vente d'origine est scellee (D14).
            # TODO : retirer CorrectionPaiement avec la fiche H-2
            # / Audit trails: one per item of the sale. No line is changed (D14).
            articles_de_la_vente = LigneArticle.objects.filter(
                vente=vente_d_origine
            ).order_by("datetime", "pk")
            nombre_de_traces_ecrites = 0
            for article_de_la_vente in articles_de_la_vente:
                CorrectionPaiement.objects.create(
                    ligne_article=article_de_la_vente,
                    ancien_moyen=ancien_moyen,
                    nouveau_moyen=nouveau_moyen,
                    raison=raison,
                    operateur=operateur,
                )
                nombre_de_traces_ecrites += 1

            # La vente CORRECTION : liee a la vente d'origine, sans article, au point de
            # vente de la vente d'origine (le formulaire n'en envoie pas), a l'operateur
            # de la correction. La raison est posee tant que la vente est en attente :
            # une vente reglee est figee.
            # / The CORRECTION sale: linked, without items, at the original sale's
            # point of sale, by the correction's operator. The reason is set while the
            # sale is still pending.
            vente_de_correction = ouvrir_vente(
                origine=SaleOrigin.LABOUTIK,
                nature=Vente.Nature.CORRECTION,
                point_de_vente=vente_d_origine.point_de_vente,
                operateur=operateur,
                vente_liee=vente_d_origine,
            )
            vente_de_correction.raison = raison
            vente_de_correction.save(update_fields=["raison"])
            # Deux reglements qui s'annulent : l'argent quitte l'ancien moyen et
            # arrive sur le nouveau.
            # / Two payments that cancel out: from the old method to the new one.
            ajouter_reglement(
                vente_de_correction,
                moyen=ancien_moyen,
                montant=-montant_corrige_en_centimes,
            )
            ajouter_reglement(
                vente_de_correction,
                moyen=nouveau_moyen,
                montant=montant_corrige_en_centimes,
            )
            # En dernier : les egalites, le numero et l'empreinte chainee.
            # / Last: equalities, number and chained fingerprint.
            encaisser_et_valider(vente_de_correction)

        logger.info(
            f"Correction paiement : vente {vente_d_origine.uuid}, "
            f"{montant_corrige_en_centimes} centimes {ancien_moyen} → {nouveau_moyen}, "
            f"{nombre_de_traces_ecrites} trace(s), par {request.user} — "
            f"raison : {raison}"
        )

        # Le detail de la vente d'origine est re-rendu (il remplace l'ancien sous la
        # ligne de la liste) : les boutons « Corriger » suivent les reglements nets,
        # la vente CORRECTION apparait dans les ventes derivees, et un message dit la
        # correction faite.
        # / The original sale's detail is re-rendered, with a confirmation message.
        vente_d_origine_relue = (
            Vente.objects.select_related("point_de_vente", "vente_liee")
            .prefetch_related(
                "ventes_derivees", "ventes_derivees__reglements", "reglements"
            )
            .get(pk=vente_d_origine.pk)
        )
        context = _contexte_du_detail_d_une_vente(vente_d_origine_relue)
        context["correction_faite"] = {
            "ancien_moyen_label": nom_du_moyen_de_paiement(ancien_moyen),
            "nouveau_moyen_label": nom_du_moyen_de_paiement(nouveau_moyen),
        }
        return render(request, "laboutik/partial/hx_detail_vente.html", context)


# --------------------------------------------------------------------------- #
#  CommandeViewSet — commandes de restaurant (Phase 4)                        #
#  CommandeViewSet — restaurant orders (Phase 4)                              #
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
#  PartDeLAdditionSerializer — une part d'une addition partagee               #
#  / PartDeLAdditionSerializer — one part of a shared bill                    #
# --------------------------------------------------------------------------- #


class PartDeLAdditionSerializer(serializers.Serializer):
    """
    Valide le POST d'une part (partial/hx_partage_addition.html, #partage-form).
    / Validates the POST of one part.

    LOCALISATION : laboutik/views.py

    Les quantites d'articles (champs quantite_<cle>) ont un nom variable : elles
    sont lues par PartageViewSet._lire_les_quantites_choisies.
    Les montants (reste, part) sont relus et recalcules par le serveur :
    ceux-ci ne servent qu'a verifier que l'ecran du caissier est a jour.
    / Article quantities have variable names and are read separately.
    """

    facon = serializers.ChoiceField(
        choices=FACONS_D_UNE_PART,
        error_messages={"invalid_choice": _("Choisissez comment payer cette part.")},
    )
    moyen = serializers.ChoiceField(
        choices=MOYENS_D_UNE_PART,
        error_messages={
            "invalid_choice": _("Une part se paie en espèces, en CB ou en chèque."),
            "required": _("Choisissez le moyen de paiement de la part."),
        },
    )
    montant_centimes = serializers.IntegerField(required=False, default=0, min_value=0)
    reste_annonce_centimes = serializers.IntegerField(
        error_messages={"required": _("Rechargez l'écran de partage.")},
    )


# --------------------------------------------------------------------------- #
#  PartageViewSet — partager une addition entre plusieurs personnes           #
#  / PartageViewSet — share a bill between several people                     #
# --------------------------------------------------------------------------- #


class PartageViewSet(viewsets.ViewSet):
    """
    Ecran pleine page pour partager une addition, et paiement de chaque part.
    / Full-page screen to share a bill, and payment of each part.

    LOCALISATION : laboutik/views.py
    REGLES : laboutik/services_addition_partagee.py (en-tete).

    UNE ADDITION = UNE VENTE EN_ATTENTE, dont les lignes sont ecrites a la commande.
    Chaque part y ajoute un reglement. La derniere part (son montant vaut le reste)
    ajoute le sien puis encaisse la vente : numero, empreinte, ticket.

    D'OU VIENT L'ADDITION (champs du POST) :
    - id_table : l'addition de la table (services_table.py) ;
    - uuid_addition : l'addition du service direct, une fois la 1re part payee ;
    - sinon : le panier de la caisse (repid-*). L'addition est creee par la 1re part.

    FLUX :
    1. Tuile « Partager » (_tuiles_paiement.html) ou bouton « Continuer le partage »
       (_encaisser_la_table.html) -> ouvrir() -> page dans #messages.
    2. Chaque part -> payer_une_part() -> la page re-rendue, a jour.
    3. Derniere part -> ecran de succes habituel (hx_return_payment_success.html).
    """

    # HasLaBoutikTerminalAccess : terminal appairé ou admin du lieu.
    # HasResponsableCaisseEnSession : un responsable a ouvert la caisse (laboutik/permissions.py).
    # / Paired terminal or venue admin, then: a manager opened the register.
    permission_classes = [HasLaBoutikTerminalAccess, HasResponsableCaisseEnSession]

    def handle_exception(self, exc):
        # Caisse pas encore ouverte : retour à l'écran d'ouverture (voir la fonction).
        # / Register not opened yet: back to the opening screen.
        reponse_caisse_fermee = _renvoyer_vers_l_ecran_d_ouverture_si_caisse_fermee(
            self, exc
        )
        if reponse_caisse_fermee is not None:
            return reponse_caisse_fermee
        return super().handle_exception(exc)

    # ----------------------------------------------------------------------- #
    #  Lecture de l'addition / Reading the bill                                #
    # ----------------------------------------------------------------------- #

    def _lire_l_addition(self, request, point_de_vente):
        """
        Trouve l'addition a partager depuis le POST.
        / Finds the bill to share from the POST.

        :return: dict (table, vente, articles_du_panier, erreur).
                 vente est None tant que la 1re part du service direct n'est pas payee :
                 articles_du_panier porte alors le panier de la caisse.
                 erreur (str) n'est pas None si l'addition ne peut pas etre partagee.
        """
        resultat = {
            "table": None,
            "vente": None,
            "articles_du_panier": [],
            "erreur": None,
        }
        id_table = request.POST.get("id_table", "")
        uuid_addition = request.POST.get("uuid_addition", "")

        if id_table:
            try:
                table = Table.objects.get(uuid=id_table, archive=False)
            except (Table.DoesNotExist, ValueError, DjangoValidationError):
                resultat["erreur"] = _("Table introuvable")
                return resultat
            resultat["table"] = table
            resultat["vente"] = vente_de_l_addition_de_la_table(table)
            if resultat["vente"] is None:
                resultat["erreur"] = _("Cette table n'a rien à payer.")
            return resultat

        if uuid_addition:
            # Une addition du service direct de CE point de vente, encore en attente
            # / A direct-service bill of THIS point of sale, still pending
            try:
                resultat["vente"] = (
                    ventes_partagees_du_comptoir()
                    .filter(uuid=uuid_addition, point_de_vente=point_de_vente)
                    .first()
                )
            except (ValueError, DjangoValidationError):
                resultat["vente"] = None
            if resultat["vente"] is None:
                resultat["erreur"] = _("Cette addition est déjà encaissée.")
            return resultat

        try:
            resultat["articles_du_panier"] = _extraire_articles_du_panier(
                request.POST, point_de_vente
            )
        except ValueError as erreur_du_panier:
            resultat["erreur"] = str(erreur_du_panier)
            return resultat
        return resultat

    def _articles_de_l_addition_au_format_panier(self, addition):
        """
        Les articles encore dus, au format du panier : ceux de la vente, sinon le panier.
        / The articles still owed, in cart format.
        """
        if addition["vente"] is not None:
            return articles_panier_de_la_vente(addition["vente"])
        return addition["articles_du_panier"]

    def _raison_du_refus(self, request, point_de_vente, addition):
        """
        Dit pourquoi cette addition ne peut pas etre partagee maintenant, ou None.
        / Tells why this bill cannot be shared now, or None.
        """
        if addition["erreur"] is not None:
            return addition["erreur"]

        if addition["table"] is not None:
            # On partage l'addition, pas un panier a moitie commande.
            # / We share the bill, not a half-ordered cart.
            if _panier_du_formulaire_a_des_articles(request.POST):
                return _("Ajoutez d'abord le panier à la table, puis partagez l'addition.")

        articles_au_format_panier = self._articles_de_l_addition_au_format_panier(
            addition
        )
        # Une addition deja partagee peut n'avoir plus aucun article du : ses parts
        # « articles » ont tout pris, il ne reste qu'un montant. Elle reste partageable.
        # / A shared bill may have no article left owed: only an amount remains.
        if addition["vente"] is not None and not articles_au_format_panier:
            return None
        return _raison_du_refus_du_partage(
            articles_au_format_panier,
            _determiner_moyens_paiement(point_de_vente, articles_au_format_panier),
        )

    def _moyens_de_la_part(self, point_de_vente, addition):
        """
        Les moyens proposes pour une part : {code, libelle}, dans l'ordre d'affichage.
        / The methods offered for a part.
        """
        articles_au_format_panier = self._articles_de_l_addition_au_format_panier(
            addition
        )
        moyens_du_point_de_vente = _determiner_moyens_paiement(
            point_de_vente, articles_au_format_panier
        )
        moyens = []
        for code_du_moyen in _moyens_d_une_part(moyens_du_point_de_vente):
            moyens.append(
                {
                    "code": code_du_moyen,
                    "libelle": PAYMENT_METHOD_TRANSLATIONS[code_du_moyen],
                }
            )
        return moyens

    # ----------------------------------------------------------------------- #
    #  Rendu de la page / Page rendering                                       #
    # ----------------------------------------------------------------------- #

    def _parts_deja_payees(self, vente):
        """
        Les parts deja payees : un reglement chacune, avec les articles qu'elle a payes.
        / The parts already paid: one payment each, with the articles it paid.
        """
        if vente is None:
            return []

        libelle_par_moyen_en_base = {}
        for code_du_moyen, moyen_en_base in MAPPING_CODES_PAIEMENT.items():
            libelle_par_moyen_en_base[moyen_en_base] = PAYMENT_METHOD_TRANSLATIONS[
                code_du_moyen
            ]

        parts = []
        for reglement in Reglement.objects.filter(vente=vente).order_by("datetime"):
            # Les unites payees par une part « articles » : ses PartDesArticles
            # (enregistrer_les_unites_payees). / The units paid by an "articles" part.
            articles_de_la_part = []
            unites_payees = reglement.parts_des_articles.select_related(
                "ligne__pricesold__productsold__product"
            )
            for unites_de_la_ligne in unites_payees:
                nom_du_produit = unites_de_la_ligne.ligne.pricesold.productsold.product.name
                articles_de_la_part.append(
                    f"{unites_de_la_ligne.quantite} × {nom_du_produit}"
                )
            parts.append(
                {
                    "heure": dj_timezone.localtime(reglement.datetime),
                    "moyen": libelle_par_moyen_en_base.get(reglement.moyen, ""),
                    "montant_centimes": reglement.montant,
                    "articles": ", ".join(articles_de_la_part),
                }
            )
        return parts

    def _rendre_la_page(
        self, request, point_de_vente, addition, message=None, statut_http=200
    ):
        """
        Rend la page pleine du partage (partial/hx_partage_addition.html).
        / Renders the full sharing page.

        :param message: dict (type "succes" ou "erreur", texte, vider_le_panier) ou None
        """
        vente = addition["vente"]
        if vente is not None:
            articles_du_partage = articles_du_partage_de_la_vente(vente)
            montants = montants_du_partage_de_la_vente(vente)
        else:
            articles_du_partage = articles_du_partage_du_panier(
                addition["articles_du_panier"]
            )
            total_du_panier = _calculer_total_panier_centimes(
                addition["articles_du_panier"]
            )
            montants = {
                "total_centimes": total_du_panier,
                "deja_paye_centimes": 0,
                "reste_centimes": total_du_panier,
            }

        titre = _("Partager l'addition")
        if addition["table"] is not None:
            titre = _("Partager l'addition · %(table)s") % {
                "table": addition["table"].name
            }

        # On peut toujours quitter la page. Un partage commence attend : une table dans
        # son bandeau, une addition du comptoir dans l'encadre « ventes en attente » de
        # l'ecran Ventes (services_addition_partagee.additions_partagees_en_cours).
        # / The page can always be left: a started sharing waits (table banner, or the
        #   Sales screen's waiting box for a counter bill).
        partage_commence = montants["deja_paye_centimes"] != 0

        # « Offrir le reste » : seulement en mode gerant (meme regle que la tuile
        # OFFRIR), et seulement quand une part est deja payee. Sans part, OFFRIR
        # offre deja toute l'addition.
        # / "Offer the rest": manager mode only, and only once a part is paid.
        peut_offrir_le_reste = (
            vente is not None
            and partage_commence
            and montants["reste_centimes"] > 0
            and _panier_peut_etre_offert(
                self._articles_de_l_addition_au_format_panier(addition), request
            )
        )

        context = {
            "titre": titre,
            "uuid_pv": str(point_de_vente.uuid),
            "type_app": request.POST.get("type_app", ""),
            "id_table": str(addition["table"].uuid) if addition["table"] else "",
            "uuid_addition": (
                str(vente.uuid) if vente is not None and addition["table"] is None else ""
            ),
            "articles_du_partage": articles_du_partage,
            "montants": montants,
            "parts": self._parts_deja_payees(vente),
            "moyens": self._moyens_de_la_part(point_de_vente, addition),
            "partage_commence": partage_commence,
            "peut_offrir_le_reste": peut_offrir_le_reste,
            "avec_table": addition["table"] is not None,
            "currency_data": CURRENCY_DATA,
            "message": message,
            # Nouvelle cle a chaque rendu : elle devient l'uuid du reglement de la
            # part. Un double envoi arrive avec la meme cle (_executer_avec_cle_idempotence).
            # / New key on each render: it becomes the part's payment uuid.
            "cle_idempotence_paiement": uuid_module.uuid4(),
        }
        reponse = render(
            request,
            "laboutik/partial/hx_partage_addition.html",
            context,
            status=statut_http,
        )
        # Table : le bandeau du ticket suit (deja paye, reste), hors bande.
        # / Table: the ticket banner follows, out of band.
        if addition["table"] is not None:
            reponse.content = (
                reponse.content.decode()
                + _bandeau_de_table_hors_bande(request, addition["table"], request.POST)
            ).encode()
        return reponse

    def _rendre_un_message(self, request, texte, statut_http=400):
        """Message d'erreur dans #messages, hors de la page. / Error outside the page."""
        context_erreur = {
            "msg_type": "warning",
            "msg_content": texte,
            "selector_bt_retour": "#messages",
        }
        return render(
            request, "laboutik/partial/hx_messages.html", context_erreur, status=statut_http
        )

    def _point_de_vente_du_post(self, request):
        """Le point de vente du POST, apres verification de l'acces du responsable."""
        uuid_pv = request.POST.get("uuid_pv")
        try:
            point_de_vente = PointDeVente.objects.get(uuid=uuid_pv)
        except (PointDeVente.DoesNotExist, ValueError, DjangoValidationError):
            return None
        _valider_acces_au_point_de_vente(request, uuid_pv)
        return point_de_vente

    # ----------------------------------------------------------------------- #
    #  1. Ouvrir la page / Open the page                                       #
    # ----------------------------------------------------------------------- #

    @action(detail=False, methods=["post"], url_path="ouvrir", url_name="ouvrir")
    def ouvrir(self, request):
        """
        POST /laboutik/partage/ouvrir/
        Ouvre l'ecran de partage de l'addition, en pleine page dans #messages.
        / Opens the bill sharing screen, full page in #messages.

        LOCALISATION : laboutik/views.py

        Envoye par la tuile « Partager » (_tuiles_paiement.html), le bouton
        « Continuer le partage » d'une table (_encaisser_la_table.html) et la reprise
        au chargement (cotton/reprendre_le_partage.html), avec tout #addition-form.
        Rien n'est ecrit : l'addition du service direct nait a la 1re part.
        """
        point_de_vente = self._point_de_vente_du_post(request)
        if point_de_vente is None:
            return self._rendre_un_message(request, _("Point de vente introuvable"), 404)

        addition = self._lire_l_addition(request, point_de_vente)
        raison_du_refus = self._raison_du_refus(request, point_de_vente, addition)
        if raison_du_refus is not None:
            return self._rendre_un_message(request, raison_du_refus)

        return self._rendre_la_page(request, point_de_vente, addition)

    # ----------------------------------------------------------------------- #
    #  2. Payer une part / Pay one part                                        #
    # ----------------------------------------------------------------------- #

    def _lire_les_quantites_choisies(self, donnees_post):
        """
        Les quantites choisies pour une part « articles » : champs quantite_<cle>.
        / The quantities chosen for an "articles" part.

        :return: dict {cle: quantite (int > 0)}
        :raises PartRefusee: quantite qui n'est pas un entier positif
        """
        quantites_par_cle = {}
        for nom_du_champ, valeur in donnees_post.items():
            if not nom_du_champ.startswith("quantite_"):
                continue
            cle = nom_du_champ[len("quantite_"):]
            try:
                quantite = int(valeur or 0)
            except (TypeError, ValueError):
                raise PartRefusee(_("Quantité invalide."))
            if quantite < 0:
                raise PartRefusee(_("Quantité invalide."))
            if quantite > 0:
                quantites_par_cle[cle] = quantite
        return quantites_par_cle

    @action(
        detail=False,
        methods=["post"],
        url_path="payer_une_part",
        url_name="payer_une_part",
    )
    def payer_une_part(self, request):
        """
        POST /laboutik/partage/payer_une_part/
        Paie une part de l'addition. La derniere part encaisse la vente.
        / Pays one part of the bill. The last part settles the sale.

        LOCALISATION : laboutik/views.py

        Envoye par #partage-form (partial/hx_partage_addition.html).
        Une seule fois par cle d'idempotence (_executer_avec_cle_idempotence) :
        la cle devient l'uuid du reglement. Les unites d'une part « articles » sont
        notees par des PartDesArticles qui pointent ce reglement.
        """
        return _executer_avec_cle_idempotence(request, self._payer_une_part)

    def _payer_une_part(self, request, uuid_transaction_impose=None):
        """
        Paie une part, dans une seule transaction.
        / Pays one part, in a single transaction.

        FLUX :
        1. Point de vente, responsable de caisse en session, addition, refus du partage.
        2. Serializer : facon, moyen, montants annonces. Moyen accepte par le PV.
        3. Service direct, 1re part : verification du stock du panier.
        4. Transaction :
           a. service direct, 1re part : le panier devient l'addition, et ses
              lignes sont ecrites dans la vente (stock reserve) ;
           b. verrous de la table et de la vente, vente toujours EN_ATTENTE ;
           c. reste relu : il doit valoir le reste annonce par l'ecran ;
           d. montant de la part, entre 1 centime et le reste ;
           e. le reglement (uuid = cle de la part) ;
           f. part « articles » : les unites payees sont notees (PartDesArticles) ;
           g. derniere part : encaisser la vente, cloturer l'addition.
        5. Reponse : la page a jour, ou l'ecran de succes (derniere part).
        """
        point_de_vente = self._point_de_vente_du_post(request)
        if point_de_vente is None:
            return self._rendre_un_message(request, _("Point de vente introuvable"), 404)

        addition = self._lire_l_addition(request, point_de_vente)
        raison_du_refus = self._raison_du_refus(request, point_de_vente, addition)
        if raison_du_refus is not None:
            return self._rendre_un_message(request, raison_du_refus)

        def _refus_sur_la_page(texte):
            message = {"type": "erreur", "texte": texte}
            return self._rendre_la_page(
                request, point_de_vente, addition, message=message, statut_http=400
            )

        serializer_de_la_part = PartDeLAdditionSerializer(data=request.POST)
        if not serializer_de_la_part.is_valid():
            premiere_erreur = list(serializer_de_la_part.errors.values())[0][0]
            return _refus_sur_la_page(str(premiere_erreur))
        donnees_de_la_part = serializer_de_la_part.validated_data
        facon = donnees_de_la_part["facon"]
        code_du_moyen = donnees_de_la_part["moyen"]

        codes_des_moyens_acceptes = []
        for moyen in self._moyens_de_la_part(point_de_vente, addition):
            codes_des_moyens_acceptes.append(moyen["code"])
        if code_du_moyen not in codes_des_moyens_acceptes:
            return _refus_sur_la_page(_("Ce moyen de paiement n'est pas accepté ici."))

        try:
            quantites_choisies = self._lire_les_quantites_choisies(request.POST)
        except PartRefusee as refus:
            return _refus_sur_la_page(str(refus))
        if facon == FACON_ARTICLES and not quantites_choisies:
            return _refus_sur_la_page(_("Choisissez les articles de cette part."))

        # Service direct, 1re part : le stock du panier est verifie avant d'ecrire.
        # / Direct service, 1st part: the cart's stock is checked before writing.
        if addition["vente"] is None:
            erreurs_stock = _valider_stock_panier(addition["articles_du_panier"])
            if erreurs_stock:
                return _refus_sur_la_page(_formater_erreurs_stock(erreurs_stock))

        cle_de_la_part = uuid_transaction_impose or uuid_module.uuid4()
        operateur = _operateur_de_la_caisse(request)
        produits_stock_negatif = []
        est_la_derniere_part = False
        montant_de_la_part = 0

        try:
            with db_transaction.atomic():
                # a. Service direct, 1re part : le panier devient l'addition.
                # / Direct service, 1st part: the cart becomes the bill.
                # Ses lignes sont ecrites tout de suite, comme « Ajouter et envoyer ».
                # / Its lines are written right away, like "Add and send".
                vente = addition["vente"]
                if vente is None:
                    vente = ouvrir_l_addition_du_panier(point_de_vente, operateur)
                    _ecrire_les_lignes_dans_la_vente(
                        vente,
                        addition["articles_du_panier"],
                        point_de_vente,
                        uuid_module.uuid4(),
                    )

                # b. Verrous : la table, puis la vente. Meme ordre que les paiements
                # de table (services_table.reprendre_la_vente_de_l_addition).
                # / Locks: table then sale, same order as table payments.
                if addition["table"] is not None:
                    Table.objects.select_for_update().get(pk=addition["table"].pk)
                vente = Vente.objects.select_for_update().get(pk=vente.pk)
                if vente.statut != Vente.Statut.EN_ATTENTE:
                    raise PartRefusee(
                        _("Cette addition vient d'être encaissée sur un autre terminal.")
                    )

                # c. Le reste relu doit etre celui que le caissier voit.
                # / The re-read remainder must be the one on screen.
                montants = montants_du_partage_de_la_vente(vente)
                reste_en_centimes = montants["reste_centimes"]
                if reste_en_centimes != donnees_de_la_part["reste_annonce_centimes"]:
                    raise PartRefusee(
                        _(
                            "L'addition a changé : le reste est maintenant de "
                            "%(reste)s. Vérifiez la part."
                        )
                        % {"reste": euros_a_la_francaise(reste_en_centimes)}
                    )

                # d. Le montant de la part / The part's amount
                if facon == FACON_ARTICLES:
                    montant_de_la_part = montant_des_unites_choisies(
                        articles_du_partage_de_la_vente(vente), quantites_choisies
                    )
                elif facon == FACON_MONTANT:
                    montant_de_la_part = donnees_de_la_part["montant_centimes"]
                else:
                    montant_de_la_part = reste_en_centimes

                if montant_de_la_part <= 0:
                    raise PartRefusee(_("Le montant de la part doit être positif."))
                if montant_de_la_part > reste_en_centimes:
                    raise PartRefusee(
                        _(
                            "La part (%(part)s) dépasse le reste à payer "
                            "(%(reste)s)."
                        )
                        % {
                            "part": euros_a_la_francaise(montant_de_la_part),
                            "reste": euros_a_la_francaise(reste_en_centimes),
                        }
                    )

                est_la_derniere_part = montant_de_la_part == reste_en_centimes

                # e. Le reglement de la part / The part's payment
                reglement_de_la_part = ajouter_reglement(
                    vente,
                    moyen=MAPPING_CODES_PAIEMENT[code_du_moyen],
                    montant=montant_de_la_part,
                    uuid=cle_de_la_part,
                )

                # f. Part « articles » : les unites choisies sont notees (une
                # PartDesArticles par ligne touchee). Les lignes ne changent pas.
                # / "Articles" part: the chosen units are recorded; lines unchanged.
                if facon == FACON_ARTICLES:
                    enregistrer_les_unites_payees(
                        vente, quantites_choisies, reglement_de_la_part
                    )

                # g. Derniere part : la vente est encaissee, l'addition terminee.
                # / Last part: the sale is settled, the bill closed.
                if est_la_derniere_part:
                    # Les lignes passent en V et sortent leur stock a l'encaissement.
                    # / Lines become VALID and take their stock out at settlement.
                    vente, produits_stock_negatif = encaisser_et_valider(vente)
                    if addition["table"] is not None:
                        cloturer_l_addition(addition["table"])

                addition["vente"] = vente
        except PartRefusee as refus:
            # Rien n'a ete ecrit. La page relue montre l'addition telle qu'elle est.
            # / Nothing was written. The page is re-read from the database.
            if addition["vente"] is not None:
                addition["vente"].refresh_from_db()
            return _refus_sur_la_page(str(refus))
        except EgaliteDeVenteRompue as erreur_d_egalite:
            # Derniere part : `encaisser_vente` refuse une vente dont les reglements
            # ne couvrent pas les lignes. Le bloc atomic a tout annule, la part comprise.
            # / Last part: the sale's payments do not cover its lines. All rolled back.
            logger.error(
                f"Part refusée (égalité de vente rompue) — cle={cle_de_la_part} : "
                f"{erreur_d_egalite}"
            )
            if addition["vente"] is not None:
                addition["vente"].refresh_from_db()
            return _refus_sur_la_page(
                _(
                    "Le paiement n'a pas été enregistré : la vente est incohérente. "
                    "Prévenez un responsable du lieu."
                )
            )

        if est_la_derniere_part:
            return self._rendre_le_succes(
                request,
                point_de_vente,
                addition,
                code_du_moyen,
                montant_de_la_part,
                cle_de_la_part,
                produits_stock_negatif,
            )

        message = {
            "type": "succes",
            "texte": _("Part payée : %(montant)s en %(moyen)s.")
            % {
                "montant": euros_a_la_francaise(montant_de_la_part),
                "moyen": PAYMENT_METHOD_TRANSLATIONS[code_du_moyen],
            },
            "ouvrir_le_tiroir": code_du_moyen == "espece",
            # Service direct : le panier de la caisse est devenu l'addition.
            # / Direct service: the POS cart has become the bill.
            "vider_le_panier": addition["table"] is None,
        }
        return self._rendre_la_page(request, point_de_vente, addition, message=message)

    # ----------------------------------------------------------------------- #
    #  3. Offrir le reste / Offer the rest                                     #
    # ----------------------------------------------------------------------- #

    @action(
        detail=False,
        methods=["post"],
        url_path="offrir_le_reste",
        url_name="offrir_le_reste",
    )
    def offrir_le_reste(self, request):
        """
        POST /laboutik/partage/offrir_le_reste/
        Mode gerant : solde l'addition en offrant ce qui reste du.
        / Manager mode: settles the bill by offering what remains due.

        LOCALISATION : laboutik/views.py
        SPEC : TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-10-clotures-et-additions-ouvertes.md
        (§5.10, D8, D10)

        Envoye par #partage-offrir-le-reste-form (partial/hx_partage_addition.html),
        bouton visible en mode gerant quand une part est deja payee.
        Une seule fois par cle d'idempotence (_executer_avec_cle_idempotence) : la cle
        devient l'uuid du reglement FREE.
        """
        return _executer_avec_cle_idempotence(request, self._offrir_le_reste)

    def _offrir_le_reste(self, request, uuid_transaction_impose=None):
        """
        Offre le reste de l'addition, dans une seule transaction.
        / Offers the bill's remainder, in a single transaction.

        FLUX :
        1. Point de vente, addition, refus du partage. L'addition doit exister (une
           part est deja payee).
        2. Mode gerant, lu en base via la session (meme regle que la tuile OFFRIR) :
           sinon refus 403.
        3. Serializer : reste annonce, cle d'idempotence.
        4. Transaction :
           a. verrous de la table puis de la vente (meme ordre que les parts), vente
              toujours EN_ATTENTE ;
           b. reste relu : il doit valoir le reste annonce, et ne pas etre nul (un
              reglement FREE a 0 est interdit par la base) ;
           c. le reste est reparti en part offerte sur les articles, dans l'ordre
              d'ecriture (repartir_le_reste_offert) ; chaque article touche est
              recalcule : offert en entier -> TVA 0, comme OFFRIR ; offert en partie
              -> il garde son taux, sinon la TVA de ce qui est paye serait effacee ;
           d. UN reglement FREE du reste (uuid = cle) ;
           e. la vente est encaissee, la table liberee.
        5. Reponse : l'ecran de succes habituel.
        """
        point_de_vente = self._point_de_vente_du_post(request)
        if point_de_vente is None:
            return self._rendre_un_message(request, _("Point de vente introuvable"), 404)

        addition = self._lire_l_addition(request, point_de_vente)
        raison_du_refus = self._raison_du_refus(request, point_de_vente, addition)
        if raison_du_refus is not None:
            return self._rendre_un_message(request, raison_du_refus)
        if addition["vente"] is None:
            return self._rendre_un_message(
                request, _("Aucune part n'est payée : utilisez « Offrir ».")
            )

        # Refus en 400 : la caisse ne remplace la page que sur 400 et 422
        # (laboutik/templates/laboutik/base.html, htmx:beforeSwap).
        # / Refusals in 400: the register only swaps on 400 and 422.
        def _refus_sur_la_page(texte):
            message = {"type": "erreur", "texte": texte}
            return self._rendre_la_page(
                request, point_de_vente, addition, message=message, statut_http=400
            )

        # Meme garde que le paiement OFFRIR : le mode gerant du responsable, lu en
        # base. Le bouton est deja cache sans lui, mais un POST force doit etre refuse.
        # / Same guard as the GIFT payment; a forged POST must be refused.
        articles_au_format_panier = self._articles_de_l_addition_au_format_panier(
            addition
        )
        if not _panier_peut_etre_offert(articles_au_format_panier, request):
            return _refus_sur_la_page(_("Seul le mode gérant peut offrir le reste."))

        serializer_de_l_offre = OffrirLeResteSerializer(data=request.POST)
        if not serializer_de_l_offre.is_valid():
            premiere_erreur = list(serializer_de_l_offre.errors.values())[0][0]
            return _refus_sur_la_page(str(premiere_erreur))
        donnees_de_l_offre = serializer_de_l_offre.validated_data

        cle_de_l_offre = (
            uuid_transaction_impose or donnees_de_l_offre["cle_idempotence_paiement"]
        )
        produits_stock_negatif = []
        reste_offert_en_centimes = 0

        try:
            with db_transaction.atomic():
                # a. Verrous : la table, puis la vente. Meme ordre que les parts.
                # / Locks: table then sale, same order as the parts.
                if addition["table"] is not None:
                    Table.objects.select_for_update().get(pk=addition["table"].pk)
                vente = Vente.objects.select_for_update().get(pk=addition["vente"].pk)
                if vente.statut != Vente.Statut.EN_ATTENTE:
                    raise PartRefusee(
                        _("Cette addition vient d'être encaissée sur un autre terminal.")
                    )

                # b. Le reste relu doit etre celui que le caissier voit, et non nul.
                # / The re-read remainder must be the one on screen, and not zero.
                reste_en_centimes = montants_du_partage_de_la_vente(vente)[
                    "reste_centimes"
                ]
                if reste_en_centimes != donnees_de_l_offre["reste_annonce_centimes"]:
                    raise PartRefusee(
                        _(
                            "L'addition a changé : le reste est maintenant de "
                            "%(reste)s. Vérifiez la part."
                        )
                        % {"reste": euros_a_la_francaise(reste_en_centimes)}
                    )
                if reste_en_centimes <= 0:
                    raise PartRefusee(_("Il ne reste rien à offrir sur cette addition."))

                # c. Le reste, reparti en part offerte sur les articles.
                # / c. The remainder, spread as offered parts over the items.
                parts_offertes = repartir_le_reste_offert(vente, reste_en_centimes)
                for ligne, part_offerte_de_la_ligne in parts_offertes:
                    ligne_offerte_en_entier = (
                        part_offerte_de_la_ligne == ligne.total_catalogue
                    )
                    if ligne_offerte_en_entier:
                        taux_tva_de_la_ligne = _taux_tva_de_la_ligne_de_caisse(
                            ligne.pricesold.productsold.product, PaymentMethod.FREE
                        )
                    else:
                        taux_tva_de_la_ligne = ligne.vat
                    appliquer_le_paiement_a_un_article(
                        ligne,
                        taux_tva=taux_tva_de_la_ligne,
                        part_offerte=part_offerte_de_la_ligne,
                    )

                # d. Un seul reglement FREE couvre tout le reste offert.
                # / d. One FREE payment covers the whole offered remainder.
                ajouter_reglement(
                    vente,
                    moyen=PaymentMethod.FREE,
                    montant=reste_en_centimes,
                    uuid=cle_de_l_offre,
                )
                reste_offert_en_centimes = reste_en_centimes

                # e. La vente est encaissee (lignes en V, stock sorti), la table
                # liberee.
                # / e. The sale is settled, the table freed.
                vente, produits_stock_negatif = encaisser_et_valider(vente)
                if addition["table"] is not None:
                    cloturer_l_addition(addition["table"])

                addition["vente"] = vente
        except PartRefusee as refus:
            # Rien n'a ete ecrit. La page relue montre l'addition telle qu'elle est.
            # / Nothing was written. The page is re-read from the database.
            addition["vente"].refresh_from_db()
            return _refus_sur_la_page(str(refus))
        except EgaliteDeVenteRompue as erreur_d_egalite:
            # `encaisser_vente` refuse une vente dont les reglements ne couvrent pas
            # les lignes. Le bloc atomic a tout annule, le reglement FREE compris.
            # / The sale's payments do not cover its lines. All rolled back.
            logger.error(
                f"Offre du reste refusée (égalité de vente rompue) — "
                f"cle={cle_de_l_offre} : {erreur_d_egalite}"
            )
            addition["vente"].refresh_from_db()
            return _refus_sur_la_page(
                _(
                    "Le paiement n'a pas été enregistré : la vente est incohérente. "
                    "Prévenez un responsable du lieu."
                )
            )

        return self._rendre_le_succes(
            request,
            point_de_vente,
            addition,
            "gift",
            reste_offert_en_centimes,
            cle_de_l_offre,
            produits_stock_negatif,
        )

    def _rendre_le_succes(
        self,
        request,
        point_de_vente,
        addition,
        code_du_moyen,
        montant_de_la_part,
        cle_de_la_part,
        produits_stock_negatif,
    ):
        """
        L'ecran de succes habituel, apres la derniere part.
        / The usual success screen, after the last part.
        """
        state = _construire_state(point_de_vente, user=request.user)
        donnees_paiement = {
            "moyen_paiement": code_du_moyen,
            "total": montant_de_la_part,
            "given_sum": 0,
            "give_back": 0,
        }
        context = {
            "currency_data": CURRENCY_DATA,
            "payment": donnees_paiement,
            "monnaie_name": state["place"]["monnaie_name"],
            "moyen_paiement": PAYMENT_METHOD_TRANSLATIONS[code_du_moyen],
            "deposit_is_present": False,
            "total": montant_de_la_part / 100,
            "state": state,
            "original_payment": None,
            "uuid_transaction": str(cle_de_la_part),
            "uuid_vente": str(addition["vente"].uuid),
            "uuid_pv": str(point_de_vente.uuid),
            "produits_stock_negatif": produits_stock_negatif,
            "avertissements_adhesion": [],
        }
        reponse = render(
            request, "laboutik/partial/hx_return_payment_success.html", context
        )
        if addition["table"] is not None:
            reponse.content = (
                reponse.content.decode()
                + _bandeau_de_table_hors_bande(request, addition["table"], request.POST)
            ).encode()
        return reponse


# --------------------------------------------------------------------------- #
#  VentesEnPauseViewSet — mettre une vente de cote, la reprendre plus tard    #
#  / VentesEnPauseViewSet — put a sale aside, resume it later                 #
# --------------------------------------------------------------------------- #


class VentesEnPauseViewSet(viewsets.ViewSet):
    """
    Ventes en pause : mettre le panier de cote, le reprendre, le supprimer.
    / Paused sales: put the cart aside, resume it, delete it.

    LOCALISATION : laboutik/views.py
    REGLES : laboutik/services_ventes_en_pause.py (en-tete).

    FLUX :
    1. Bouton « Mettre en pause » du ticket (cotton/addition.html) -> mettre_en_pause().
    2. Ecran Ventes, encadre « N ventes en attente » (partial/_ventes_en_pause.html) :
       - « Reprendre » -> reprendre() : redirection vers la caisse de son point de
         vente avec ?reprendre=<uuid>. point_de_vente() lit la vente en pause, remet
         ses lignes dans le panier (partial/_reprendre_la_vente.html) et la supprime ;
       - « Supprimer » -> supprimer() : l'encadre est re-rendu.
    """

    permission_classes = [HasLaBoutikTerminalAccess, HasResponsableCaisseEnSession]

    def handle_exception(self, exc):
        # Caisse pas encore ouverte : retour à l'écran d'ouverture (voir la fonction).
        # / Register not opened yet: back to the opening screen.
        reponse_caisse_fermee = _renvoyer_vers_l_ecran_d_ouverture_si_caisse_fermee(
            self, exc
        )
        if reponse_caisse_fermee is not None:
            return reponse_caisse_fermee
        return super().handle_exception(exc)

    def _message(self, request, texte, type_de_message="warning", action="", statut_http=400):
        """Message dans #messages. / Message in #messages."""
        context_du_message = {
            "msg_type": type_de_message,
            "msg_content": texte,
            "action": action,
            "selector_bt_retour": "#messages",
        }
        reponse = render(
            request,
            "laboutik/partial/hx_messages.html",
            context_du_message,
            status=statut_http,
        )
        # Depuis l'ecran Ventes, les boutons visent l'encadre : un message va
        # dans la couche #messages. / From the Sales screen, messages go to #messages.
        reponse["HX-Retarget"] = "#messages"
        reponse["HX-Reswap"] = "outerHTML"
        return reponse

    def _vente_en_pause_postee(self, request):
        """La vente en pause du POST (uuid_vente), ou None.
        / The POSTed paused sale (uuid_vente), or None."""
        try:
            return (
                ventes_en_pause_du_lieu()
                .filter(uuid=request.POST.get("uuid_vente", ""))
                .first()
            )
        except (ValueError, DjangoValidationError):
            return None

    @action(detail=False, methods=["post"], url_path="mettre_en_pause", url_name="mettre_en_pause")
    def mettre_en_pause(self, request):
        """
        POST /laboutik/pause/mettre_en_pause/
        Met le panier de la caisse de cote : il devient une vente en pause.
        / Puts the POS cart aside: it becomes a paused sale.

        LOCALISATION : laboutik/views.py

        Envoye par le bouton « Mettre en pause » du ticket (cotton/addition.html),
        avec tout #addition-form (hx-include).

        FLUX :
        1. Point de vente et carte primaire.
        2. Refus avant toute ecriture : une table (son addition est deja gardee),
           un panier vide, un article qui ne passe pas par une addition
           (services_table.raison_du_refus_d_un_article_de_table), un stock
           insuffisant (les lignes vont le reserver).
        3. Une transaction : la Vente EN_ATTENTE de la pause
           (services_ventes_en_pause.ouvrir_la_vente_en_pause), puis ses lignes O
           (_ecrire_les_lignes_dans_la_vente). Le stock est reserve, pas sorti.
        4. Message de succes ; le bouton Retour vide le panier (manageReset).

        Un 2e appui avec la meme cle (reponse perdue) n'ecrit rien une 2e fois :
        voir _executer_un_envoi_une_seule_fois.
        / A second tap with the same key writes nothing twice.
        """
        return _executer_un_envoi_une_seule_fois(
            request,
            self._mettre_en_pause_avec_la_cle,
            self._reponse_pause_deja_enregistree,
        )

    def _reponse_pause_deja_enregistree(self, request):
        """
        La pause de ce panier est deja enregistree : on le dit, et le panier se vide.
        / This cart's pause is already saved: say so, and empty the cart.
        """
        return self._message(
            request,
            _("Cette vente est déjà en pause. Retrouvez-la dans l'écran Ventes."),
            type_de_message="success",
            action="manageReset();",
            statut_http=200,
        )

    def _mettre_en_pause_avec_la_cle(self, request, cle_de_l_envoi):
        """
        Ecrit la vente en pause. Ses lignes portent la cle de l'envoi
        (uuid_transaction), ou un nouvel uuid si la page n'a pas de cle.
        / Writes the paused sale. Its lines carry the send key, or a new uuid.

        :param request: POST de #addition-form
        :param cle_de_l_envoi: uuid.UUID, ou None
        :return: HttpResponse (message dans #messages)
        """
        uuid_pv = request.POST.get("uuid_pv")
        try:
            point_de_vente = PointDeVente.objects.get(uuid=uuid_pv)
        except (PointDeVente.DoesNotExist, ValueError, DjangoValidationError):
            return self._message(request, _("Point de vente introuvable"), statut_http=404)
        _valider_acces_au_point_de_vente(request, uuid_pv)

        if request.POST.get("id_table", ""):
            return self._message(
                request,
                _("Une table garde déjà son addition : la pause sert aux ventes sans table."),
            )

        try:
            articles_du_panier = _extraire_articles_du_panier(request.POST, point_de_vente)
        except ValueError as erreur_du_panier:
            return self._message(request, str(erreur_du_panier))
        if not articles_du_panier:
            return self._message(request, _("Panier vide."))

        for article_du_panier in articles_du_panier:
            raison_du_refus = raison_du_refus_d_un_article_de_table(article_du_panier)
            if raison_du_refus is not None:
                return self._message(
                    request,
                    _("Cette vente ne peut pas être mise en pause. %(raison)s")
                    % {"raison": raison_du_refus},
                )

        erreurs_stock = _valider_stock_panier(articles_du_panier)
        if erreurs_stock:
            return self._message(request, _formater_erreurs_stock(erreurs_stock))

        # La cle de l'envoi devient l'uuid_transaction des lignes : c'est la trace
        # que _executer_un_envoi_une_seule_fois relit.
        # / The send key becomes the lines' uuid_transaction (the replay trace).
        uuid_des_lignes = cle_de_l_envoi
        if uuid_des_lignes is None:
            uuid_des_lignes = uuid_module.uuid4()

        with db_transaction.atomic():
            vente_en_pause = ouvrir_la_vente_en_pause(
                point_de_vente,
                _operateur_de_la_caisse(request),
            )
            _ecrire_les_lignes_dans_la_vente(
                vente_en_pause, articles_du_panier, point_de_vente, uuid_des_lignes
            )
        reponse = self._message(
            request,
            _("Vente mise en pause. Retrouvez-la dans l'écran Ventes."),
            type_de_message="success",
            action="manageReset();",
            statut_http=200,
        )
        return reponse

    @action(detail=False, methods=["post"], url_path="reprendre", url_name="reprendre")
    def reprendre(self, request):
        """
        POST /laboutik/pause/reprendre/?<params_ventes>
        Reprend une vente en pause : retour a la caisse avec ses articles.
        / Resumes a paused sale: back to the POS with its articles.

        LOCALISATION : laboutik/views.py

        Envoye par « Reprendre » de l'encadre des ventes en pause (ecran Ventes).

        FLUX :
        1. La vente en pause (uuid_vente), carte primaire sur son point de vente.
        2. HX-Redirect vers la caisse de son point de vente, avec ?reprendre=<uuid>.
           Rien n'est supprime ici : c'est point_de_vente() qui lit la vente en pause,
           rend ses lignes (partial/_reprendre_la_vente.html) puis la supprime. Si la
           caisse ne se charge jamais, la vente en pause reste en base.
        Le panier de la caisse est vide a ce moment : l'ecran Ventes a remplace la page.
        """
        vente_en_pause = self._vente_en_pause_postee(request)
        if vente_en_pause is None:
            return self._message(request, _("Cette vente en pause n'existe plus."), statut_http=404)
        if vente_en_pause.point_de_vente is None:
            return self._message(request, _("Point de vente introuvable"), statut_http=404)

        _valider_acces_au_point_de_vente(
            request, str(vente_en_pause.point_de_vente.uuid)
        )

        parametres_de_la_caisse = urlencode(
            {
                "uuid_pv": str(vente_en_pause.point_de_vente.uuid),
                "type_app": request.GET.get("type_app", "unknown"),
                "reprendre": str(vente_en_pause.uuid),
            }
        )
        reponse = HttpResponse(status=204)
        reponse["HX-Redirect"] = (
            f"{reverse('laboutik-caisse-point_de_vente')}?{parametres_de_la_caisse}"
        )
        return reponse

    @action(detail=False, methods=["post"], url_path="supprimer", url_name="supprimer")
    def supprimer(self, request):
        """
        POST /laboutik/pause/supprimer/?<params_ventes>
        Supprime une vente en pause, puis re-rend l'encadre de l'ecran Ventes.
        / Deletes a paused sale, then re-renders the Sales screen box.

        LOCALISATION : laboutik/views.py

        Envoye par « Supprimer » (confirmation en deux temps,
        partial/_ventes_en_pause.html). Rien n'a ete vendu : ses lignes O et sa vente
        sont effacees, son stock reserve redevient disponible.

        Meme controle que reprendre() : le responsable de la session doit avoir acces
        au point de vente de la vente en pause (sinon PermissionDenied, 403).
        / Same check as reprendre(): the session manager must access the sale's POS.
        """
        vente_en_pause = self._vente_en_pause_postee(request)
        if vente_en_pause is not None:
            if vente_en_pause.point_de_vente is not None:
                _valider_acces_au_point_de_vente(
                    request, str(vente_en_pause.point_de_vente.uuid)
                )
            # Relue sous verrou : une autre caisse a pu la reprendre entre-temps.
            # / Re-read under lock: another terminal may have resumed it.
            supprimer_la_vente_en_pause(str(vente_en_pause.uuid))
        params_ventes = _construire_params_ventes(
            request.GET.get("uuid_pv", ""),
            request.GET.get("type_app", ""),
        )
        return render(
            request,
            "laboutik/partial/_ventes_en_pause.html",
            {
                "ventes_en_pause": ventes_en_pause(),
                "additions_partagees": _additions_partagees_pour_l_ecran_ventes(request),
                "params_ventes": params_ventes,
            },
        )


class CommandeViewSet(viewsets.ViewSet):
    """
    Les commandes de restaurant : l'addition d'une table, ses tables temporaires.
    / Restaurant orders: a table's bill, its temporary tables.

    LOCALISATION : laboutik/views.py
    REGLES : laboutik/services_table.py (en-tete).

    Flux / Flow :
    1. ajouter_a_la_table() / envoyer_en_preparation() → les lignes O du panier dans
       la vente de l'addition, puis les tickets de preparation.
    2. reimprimer() → renvoie les tickets des envois de l'addition.
    3. ajouter_table() / supprimer_table() → tables temporaires de la caisse.
    Le paiement passe par PaiementViewSet (id_table), le partage par PartageViewSet.
    """

    permission_classes = [HasLaBoutikTerminalAccess, HasResponsableCaisseEnSession]

    def handle_exception(self, exc):
        # Caisse pas encore ouverte : retour à l'écran d'ouverture (voir la fonction).
        # / Register not opened yet: back to the opening screen.
        reponse_caisse_fermee = _renvoyer_vers_l_ecran_d_ouverture_si_caisse_fermee(
            self, exc
        )
        if reponse_caisse_fermee is not None:
            return reponse_caisse_fermee
        return super().handle_exception(exc)

    # ----------------------------------------------------------------------- #
    #  2 bis. Ajouter le panier de la caisse a l'addition d'une table          #
    #  2b. Add the POS cart to a table bill                                    #
    # ----------------------------------------------------------------------- #

    def _lire_la_table_et_le_panier(self, request, panier_vide_accepte):
        """
        Lit le point de vente, la table et le panier de #addition-form.
        / Reads the POS, the table and the cart from #addition-form.

        LOCALISATION : laboutik/views.py

        Partage par ajouter_a_la_table() et envoyer_en_preparation().
        Verifie la carte primaire. Refuse, AVANT toute ecriture, ce qui ne passe pas
        par une table (services_table.raison_du_refus_d_un_article_de_table) et ce
        qui depasse le stock disponible (_valider_stock_panier).

        :param request: POST de #addition-form
        :param panier_vide_accepte: False = un panier vide est une erreur
        :return: tuple (point_de_vente, table, articles_du_panier, reponse_d_erreur).
                 reponse_d_erreur n'est pas None si la lecture a echoue.
        """

        def _erreur(message, statut_http):
            context_erreur = {
                "msg_type": "warning",
                "msg_content": message,
                "selector_bt_retour": "#messages",
            }
            reponse = render(
                request,
                "laboutik/partial/hx_messages.html",
                context_erreur,
                status=statut_http,
            )
            return None, None, None, reponse

        uuid_pv = request.POST.get("uuid_pv")
        try:
            point_de_vente = PointDeVente.objects.get(uuid=uuid_pv)
        except (PointDeVente.DoesNotExist, ValueError, DjangoValidationError):
            return _erreur(_("Point de vente introuvable"), 404)

        _valider_acces_au_point_de_vente(request, uuid_pv)

        try:
            table = Table.objects.get(uuid=request.POST.get("id_table"), archive=False)
        except (Table.DoesNotExist, ValueError, DjangoValidationError):
            return _erreur(_("Table introuvable"), 404)

        try:
            articles_du_panier = _extraire_articles_du_panier(
                request.POST, point_de_vente
            )
        except ValueError as erreur_du_panier:
            return _erreur(str(erreur_du_panier), 400)

        if not articles_du_panier and not panier_vide_accepte:
            return _erreur(_("Panier vide."), 400)

        # Un seul article refuse bloque tout l'envoi.
        # / One refused article blocks the whole send.
        for article_du_panier in articles_du_panier:
            raison_du_refus = raison_du_refus_d_un_article_de_table(article_du_panier)
            if raison_du_refus is not None:
                return _erreur(raison_du_refus, 400)

        erreurs_stock = _valider_stock_panier(articles_du_panier)
        if erreurs_stock:
            return _erreur(_formater_erreurs_stock(erreurs_stock), 400)

        return point_de_vente, table, articles_du_panier, None

    def _lire_la_table_postee(self, request):
        """
        Lit la table de #addition-form et verifie la carte primaire, sans le panier.
        / Reads the table from #addition-form and checks the primary card, not the cart.

        Partage par reimprimer() et supprimer_table().

        :param request: POST de #addition-form
        :return: tuple (table, reponse_d_erreur)
        """
        uuid_pv = request.POST.get("uuid_pv")
        _valider_acces_au_point_de_vente(request, uuid_pv)

        try:
            return (
                Table.objects.get(uuid=request.POST.get("id_table"), archive=False),
                None,
            )
        except (Table.DoesNotExist, ValueError, DjangoValidationError):
            context_erreur = {
                "msg_type": "warning",
                "msg_content": _("Table introuvable"),
                "selector_bt_retour": "#messages",
            }
            reponse = render(
                request,
                "laboutik/partial/hx_messages.html",
                context_erreur,
                status=404,
            )
            return None, reponse

    def _reponse_de_succes_de_table(
        self, request, table, message, msg_type="success"
    ):
        """
        Message de succes dans #messages + bandeau de table a jour (hors bande).
        Le bouton Retour vide le panier (manageReset) : il est sur l'addition.
        / Success message + up-to-date table banner. Back empties the cart.
        """
        context_du_succes = {
            "msg_type": msg_type,
            "msg_content": message,
            "action": "manageReset();",
            "selector_bt_retour": "#messages",
        }
        reponse = render(request, "laboutik/partial/hx_messages.html", context_du_succes)
        reponse.content = (
            reponse.content.decode()
            + _bandeau_de_table_hors_bande(request, table, request.POST)
        ).encode()
        return reponse

    @action(
        detail=False,
        methods=["post"],
        url_path="ajouter_a_la_table",
        url_name="ajouter_a_la_table",
    )
    def ajouter_a_la_table(self, request):
        """
        POST /laboutik/commande/ajouter_a_la_table/
        Ajoute le panier de la caisse a l'addition de la table choisie.
        / Adds the POS cart to the chosen table's bill.

        LOCALISATION : laboutik/views.py

        Envoye par la touche « Ajouter a la table » (partial/win_bottom_right.html),
        avec tout #addition-form (hx-include).

        Corps (POST form, #addition-form) :
        - uuid_pv, type_app : le point de vente et le type d'appareil
        - id_table : la table choisie
        - repid-<product>--<price> : les articles du panier

        Le panier part en preparation par defaut : le serveur commande en un appui.
        Voir _ajouter_le_panier_et_envoyer pour le flux.
        Un 2e appui avec la meme cle (reponse perdue) n'ecrit rien une 2e fois :
        voir _executer_un_envoi_une_seule_fois.
        / A second tap with the same key writes nothing twice.
        """

        def ajouter_avec_la_cle(request, cle_de_l_envoi):
            return self._ajouter_le_panier_et_envoyer(
                request, panier_vide_accepte=False, cle_de_l_envoi=cle_de_l_envoi
            )

        return _executer_un_envoi_une_seule_fois(
            request, ajouter_avec_la_cle, self._reponse_envoi_deja_enregistre
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="envoyer_en_preparation",
        url_name="envoyer_en_preparation",
    )
    def envoyer_en_preparation(self, request):
        """
        POST /laboutik/commande/envoyer_en_preparation/
        Envoie en preparation ce que la table n'a pas encore envoye.
        / Sends to preparation what the table has not sent yet.

        LOCALISATION : laboutik/views.py

        Envoye par la touche « Envoi prepa » (partial/win_bottom_right.html),
        avec tout #addition-form (hx-include).

        Accepte un panier vide : la touche rattrape les articles de l'addition qui
        n'ont pas encore ete envoyes.
        Voir _ajouter_le_panier_et_envoyer pour le flux.
        Meme protection contre un 2e appui que ajouter_a_la_table().
        / Same protection against a second tap as ajouter_a_la_table().
        """

        def envoyer_avec_la_cle(request, cle_de_l_envoi):
            return self._ajouter_le_panier_et_envoyer(
                request, panier_vide_accepte=True, cle_de_l_envoi=cle_de_l_envoi
            )

        return _executer_un_envoi_une_seule_fois(
            request, envoyer_avec_la_cle, self._reponse_envoi_deja_enregistre
        )

    def _reponse_envoi_deja_enregistre(self, request):
        """
        L'envoi de ce panier est deja enregistre : on le dit, avec le bandeau de la
        table a jour, et le panier se vide.
        / This cart's send is already saved: say so, with the table banner up to date.

        La reponse du 1er envoi s'est perdue : le bandeau affiche encore l'addition
        d'avant. On le renvoie donc, comme apres un envoi reussi.
        / The first response was lost: the banner is stale, so it is sent again.
        """
        table, reponse_d_erreur = self._lire_la_table_postee(request)
        if reponse_d_erreur is not None:
            return reponse_d_erreur
        return self._reponse_de_succes_de_table(
            request,
            table,
            _(
                "Déjà ajouté à la table %(nom)s. Rien n'a été envoyé une deuxième fois."
            )
            % {"nom": table.name},
        )

    def _ajouter_le_panier_et_envoyer(
        self, request, panier_vide_accepte, cle_de_l_envoi=None
    ):
        """
        Ajoute le panier a l'addition, puis envoie en preparation ce qui ne l'est pas.
        / Adds the cart to the bill, then sends to preparation what was not sent yet.

        LOCALISATION : laboutik/views.py

        Partage par ajouter_a_la_table() et envoyer_en_preparation().

        FLUX :
        1. _lire_la_table_et_le_panier : PV, carte primaire, table, panier, refus.
        2. Panier vide → message, rien ne change : tout ce qui est sur l'addition a
           deja ete envoye (une ligne n'existe que si elle a ete envoyee).
        3. services_table.ouvrir_l_addition_de_la_table (Vente EN_ATTENTE ouverte au
           1er envoi, avec sa table ; table OCCUPEE), puis les lignes de l'envoi dans
           la vente (_ecrire_les_lignes_dans_la_vente), au statut O, avec un nouvel
           uuid d'envoi : leur stock est reserve, il sortira a l'encaissement.
        4. Apres le commit : les tickets de l'envoi, decoupes par imprimante de
           categorie du point de vente (printing/tasks.py:imprimer_commande).
           Une categorie sans imprimante pour ce point de vente ne produit pas de
           ticket : c'est normal (boissons au bar).
        5. Message de succes + bandeau de table a jour (hors bande). Le panier est
           sur l'addition, meme s'il ne contenait rien a preparer. Une imprimante
           desactivee est signalee dans le message.

        :param request: POST de #addition-form
        :param panier_vide_accepte: False = un panier vide est une erreur
        :param cle_de_l_envoi: uuid.UUID de #addition-form (cle_idempotence_envoi),
            ou None. Elle devient l'uuid de l'envoi : c'est la trace que relit
            _executer_un_envoi_une_seule_fois.
        :return: message de succes ou d'erreur, dans #messages
        """
        point_de_vente, table, articles_du_panier, reponse_d_erreur = (
            self._lire_la_table_et_le_panier(request, panier_vide_accepte)
        )
        if reponse_d_erreur is not None:
            return reponse_d_erreur

        if not articles_du_panier:
            context_erreur = {
                "msg_type": "info",
                "msg_content": _("Rien à envoyer : tout est déjà en préparation."),
                "selector_bt_retour": "#messages",
            }
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                context_erreur,
                status=400,
            )

        with db_transaction.atomic():
            vente_de_l_addition = ouvrir_l_addition_de_la_table(
                table,
                point_de_vente,
                _operateur_de_la_caisse(request),
            )
            # Les lignes d'un envoi partagent son uuid (uuid_transaction) : la cle de
            # l'envoi, ou un nouvel uuid si la page n'a pas de cle.
            # / A send's lines share its uuid: the send key, or a new uuid.
            if cle_de_l_envoi is not None:
                uuid_de_l_envoi = str(cle_de_l_envoi)
            else:
                uuid_de_l_envoi = str(uuid_module.uuid4())
            _ecrire_les_lignes_dans_la_vente(
                vente_de_l_addition, articles_du_panier, point_de_vente, uuid_de_l_envoi
            )
            l_envoi_part_en_preparation = l_envoi_demande_une_preparation(
                uuid_de_l_envoi
            )

            # L'impression part apres le commit : la tache relit les lignes.
            # robust=True : si le broker ne repond pas, Django journalise l'erreur et
            # la reponse reste un succes. Sans lui, l'erreur remonterait APRES le
            # commit : 500 alors que l'envoi est enregistre, panier non vide, et un
            # 2e appui ecrirait les lignes (et reserverait le stock) en double.
            # Le bouton « Réimprimer » sert de rattrapage.
            # / Printing starts after commit. robust=True: a broker failure is logged
            # and the response stays a success, never a 500 after the commit.
            if l_envoi_part_en_preparation:
                nom_du_schema = connection.schema_name
                db_transaction.on_commit(
                    lambda: imprimer_commande.delay(uuid_de_l_envoi, nom_du_schema),
                    robust=True,
                )

        if not l_envoi_part_en_preparation:
            return self._reponse_de_succes_de_table(
                request, table, _("Ajouté à la table %(nom)s") % {"nom": table.name}
            )

        noms_desactivees = noms_des_imprimantes_desactivees([uuid_de_l_envoi])
        if noms_desactivees:
            return self._reponse_de_succes_de_table(
                request,
                table,
                _(
                    "Envoyé pour %(nom)s, mais aucun ticket pour : %(imprimantes)s "
                    "(imprimante désactivée)."
                )
                % {"nom": table.name, "imprimantes": ", ".join(noms_desactivees)},
                msg_type="warning",
            )

        return self._reponse_de_succes_de_table(
            request,
            table,
            _("Envoyé en préparation pour %(nom)s") % {"nom": table.name},
        )

    @action(
        detail=False,
        methods=["post"],
        url_path="reimprimer",
        url_name="reimprimer",
    )
    def reimprimer(self, request):
        """
        POST /laboutik/commande/reimprimer/
        Relance les tickets des articles de la table en preparation.
        / Prints again the tickets of the table's articles in preparation.

        LOCALISATION : laboutik/views.py

        Envoye par le bouton « Réimprimer » du bandeau de table
        (partial/_addition_de_table.html), avec tout #addition-form (hx-include).
        Le panier en cours n'est pas touche.
        """
        table, reponse_d_erreur = self._lire_la_table_postee(request)
        if reponse_d_erreur is not None:
            return reponse_d_erreur

        envois_a_reimprimer = envois_a_reimprimer_de_la_table(table)
        if not envois_a_reimprimer:
            context_erreur = {
                "msg_type": "info",
                "msg_content": _("Rien à réimprimer."),
                "selector_bt_retour": "#messages",
            }
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                context_erreur,
                status=400,
            )

        # Broker injoignable : rien n'est ecrit en base, on le dit au serveur.
        # / Unreachable broker: nothing is written, the waiter is told.
        nom_du_schema = connection.schema_name
        try:
            for uuid_de_l_envoi in envois_a_reimprimer:
                imprimer_commande.delay(str(uuid_de_l_envoi), nom_du_schema)
        except Exception:
            logger.exception(
                f"[{nom_du_schema}] Échec de la demande de réimpression "
                f"pour la table {table.name}."
            )
            context_erreur = {
                "msg_type": "warning",
                "msg_content": _(
                    "Les tickets n'ont pas pu être envoyés aux imprimantes. "
                    "Réessayez dans un instant."
                ),
                "selector_bt_retour": "#messages",
            }
            # 400 : le hook htmx:beforeSwap de base.html n'affiche que 400 et 422.
            # / 400: base.html's beforeSwap hook only swaps 400 and 422.
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                context_erreur,
                status=400,
            )

        context_du_succes = {
            "msg_type": "success",
            "msg_content": _("Tickets relancés pour %(nom)s") % {"nom": table.name},
            "selector_bt_retour": "#messages",
        }
        return render(request, "laboutik/partial/hx_messages.html", context_du_succes)

    @action(
        detail=False,
        methods=["post"],
        url_path="supprimer_table",
        url_name="supprimer_table",
    )
    def supprimer_table(self, request):
        """
        POST /laboutik/commande/supprimer_table/
        Retire la table de la salle, puis revient a la grille des tables.
        / Removes the table from the room, then goes back to the table grid.

        LOCALISATION : laboutik/views.py

        Envoye par le bouton « Supprimer la table » du bandeau
        (partial/_addition_de_table.html), apres sa confirmation en deux temps
        (addition.js:additionArmerSuppressionTable).

        FLUX :
        1. Lit la table et verifie la carte primaire.
        2. services_table.supprimer_la_table : refus si la table est definitive
           (creee dans l'admin) ou si elle doit de l'argent.
        3. Reponse HX-Redirect vers la grille des tables : rechargement complet.
        """
        table, reponse_d_erreur = self._lire_la_table_postee(request)
        if reponse_d_erreur is not None:
            return reponse_d_erreur

        try:
            supprimer_la_table(table)
        except TableDefinitive:
            context_erreur = {
                "msg_type": "warning",
                "msg_content": _(
                    "Cette table est définitive : elle se gère depuis "
                    "l'administration."
                ),
                "selector_bt_retour": "#messages",
            }
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                context_erreur,
                status=400,
            )
        except TableAvecUnSoldeDu:
            context_erreur = {
                "msg_type": "warning",
                "msg_content": _(
                    "Cette table doit encore de l'argent : encaissez-la avant "
                    "de la supprimer."
                ),
                "selector_bt_retour": "#messages",
            }
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                context_erreur,
                status=400,
            )

        reponse = HttpResponse(status=204)
        reponse["HX-Redirect"] = _url_de_la_grille_des_tables(
            request.POST.get("uuid_pv", ""),
            request.POST.get("type_app", "unknown"),
        )
        return reponse


class ArticlePanelViewSet(viewsets.ViewSet):
    """
    Panel contextuel article POS — menu d'actions et ses écrans.
    Ouvert par un toucher sur une tuile, en mode édition (mode_edition.js).
    / Article context panel for POS — actions menu and its screens.
    Opened by a tap on a tile, in edit mode.

    LOCALISATION : laboutik/views.py

    DROITS : tout le panneau est réservé au responsable de caisse en MODE GÉRANT.
    Chaque méthode appelle _verifier_mode_gerant() (403 sinon). La caisse ne
    propose le mode édition qu'à lui (common_user_interface.html).
    / The whole panel is manager mode only: every method checks it (403 otherwise).

    URLS (voir laboutik/urls.py) :
        GET  /laboutik/article-panel/{product_uuid}/panel/  → menu principal
        GET  /laboutik/article-panel/{product_uuid}/stock/   → vue stock
        POST /laboutik/article-panel/{product_uuid}/stock/{action}/ → action stock
        Catégorie, points de vente, tarifs, apparence : article-panel/<uuid>/...

    TEMPLATES :
        laboutik/partial/article_panel.html       → menu principal
        laboutik/partial/article_panel_stock.html  → vue stock détaillée
        laboutik/partial/article_panel_*.html      → écrans du mode gérant
    """

    # HasLaBoutikTerminalAccess : terminal appairé ou admin du lieu.
    # HasResponsableCaisseEnSession : un responsable a ouvert la caisse (laboutik/permissions.py).
    # / Paired terminal or venue admin, then: a manager opened the register.
    permission_classes = [HasLaBoutikTerminalAccess, HasResponsableCaisseEnSession]

    def handle_exception(self, exc):
        # Caisse pas encore ouverte : retour à l'écran d'ouverture (voir la fonction).
        # / Register not opened yet: back to the opening screen.
        reponse_caisse_fermee = _renvoyer_vers_l_ecran_d_ouverture_si_caisse_fermee(
            self, exc
        )
        if reponse_caisse_fermee is not None:
            return reponse_caisse_fermee
        return super().handle_exception(exc)

    def initial(self, request, *args, **kwargs):
        """
        GARDE CENTRALE — seuls les articles de vente se modifient depuis la caisse
        (l_article_se_modifie_depuis_la_caisse : jamais une adhésion, un billet,
        une recharge ni un produit technique). INDISPENSABLE : elle couvre TOUS
        les écrans et toutes les actions du panneau, y compris un POST forgé,
        sans dépendre de chaque méthode. Seul le menu (« panel ») passe : pour un
        autre article, il affiche « se modifie dans l'administration ».
        / Central guard: only sale articles; covers every screen and action.

        Lancée par DRF avant la méthode, après les permissions (initial()).
        """
        super().initial(request, *args, **kwargs)
        uuid_de_l_article = kwargs.get("product_uuid")
        if uuid_de_l_article is None or self.action == "panel":
            return
        product = get_object_or_404(Product, uuid=uuid_de_l_article)
        if not l_article_se_modifie_depuis_la_caisse(product):
            raise PermissionDenied(_("Cet article se modifie dans l'administration."))

    ACTIONS_AUTORISEES = ["reception", "perte", "ajustement"]

    # Mapping action URL → TypeMouvement / URL action → movement type mapping
    ACTION_TYPE_MAP = {
        "reception": TypeMouvement.RE,
        "perte": TypeMouvement.PE,
        "ajustement": TypeMouvement.AJ,
    }

    def panel(self, request, product_uuid):
        """
        GET — Menu principal du panel contextuel.
        / GET — Main menu of the context panel.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(
            Product.objects.select_related(
                "categorie_pos__tva", *RELATIONS_POUR_LA_TVA_ET_LE_COMPTE
            ),
            uuid=product_uuid,
        )
        # Adhésion, billet, recharge, produit technique : pas de menu, un renvoi
        # vers l'administration (voir initial()).
        # / Not a sale article: no menu, a pointer to the admin.
        if not l_article_se_modifie_depuis_la_caisse(product):
            nature_de_l_article = "autre"
            if product.categorie_article == Product.ADHESION:
                nature_de_l_article = "adhesion"
            elif product.categorie_article in [Product.BILLET, Product.FREERES]:
                nature_de_l_article = "billet"
            return render(
                request,
                "laboutik/partial/article_panel_admin_seulement.html",
                {"product": product, "nature_de_l_article": nature_de_l_article},
            )
        # Le bouton Stock est toujours actif : son écran porte l'interrupteur du
        # suivi. Stock suivi : le bouton montre ce qui reste (même texte et mêmes
        # couleurs que la pastille des tuiles). Sinon : « non suivi ».
        # / The Stock button is always active. Tracked stock: the button shows
        #   what is left. Otherwise: "non suivi".
        stock_suivi = stock_suivi_du_produit_ou_none(product)
        le_stock_est_suivi = stock_suivi is not None
        stock_restant = None
        if le_stock_est_suivi:
            stock_restant = {
                "quantite_lisible": _formater_stock_lisible(
                    stock_suivi.quantite, stock_suivi.unite
                ),
                "en_alerte": stock_suivi.est_en_alerte(),
                "en_rupture": stock_suivi.est_en_rupture(),
            }

        # Bouton « Points de vente » : les noms des points de vente visibles qui
        # proposent l'article. / The visible points of sale offering the article.
        noms_des_points_de_vente = list(
            product.points_de_vente.filter(hidden=False)
            .order_by("name")
            .values_list("name", flat=True)
        )

        context = {
            "product": product,
            "le_stock_est_suivi": le_stock_est_suivi,
            "stock_restant": stock_restant,
            "noms_des_points_de_vente": noms_des_points_de_vente,
            # Fiche en tête du menu : mini-tuile, catégorie, TVA de l'article.
            # / Card at the top of the menu: mini tile, category, VAT.
            "apparence": apparence_de_l_article(product),
            # TVA et compte comptable que la vente prendra (règles de l'export).
            # / VAT and account the sale will use (export rules).
            "compta": tva_et_compte_de_l_article(
                product,
                comptes_du_plan_par_defaut_du_lieu(),
                Configuration.get_solo().vat_taxe,
            ),
        }
        return render(request, "laboutik/partial/article_panel.html", context)

    def stock_detail(self, request, product_uuid):
        """
        GET — Écran Stock. Trois états, selon l'interrupteur « Suivre le stock » :
        - stock suivi (ON) : quantité, opérations, vente hors stock ;
        - stock désactivé (OFF) : formulaire « Reprendre le suivi » ;
        - pas de stock (OFF) : formulaire « Commencer le suivi ».
        / GET — Stock screen: tracked (ON), deactivated or missing (OFF).
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        stock_du_produit = Stock.objects.filter(product=product).first()

        le_stock_est_suivi = stock_du_produit is not None and stock_du_produit.actif
        if le_stock_est_suivi:
            context = _build_stock_context(product, stock_du_produit)
            return render(request, "laboutik/partial/article_panel_stock.html", context)

        context = self._contexte_stock_non_suivi(product, stock_du_produit)
        return render(
            request, "laboutik/partial/article_panel_stock_non_suivi.html", context
        )

    def stock_action(self, request, product_uuid, action):
        """
        POST — Exécute une action stock (reception/perte/ajustement).
        Retourne la vue stock mise à jour + header HX-Trigger.
        / POST — Execute a stock action. Returns updated stock view + HX-Trigger header.
        """
        self._verifier_mode_gerant(request)

        # Valider l'action contre la whitelist / Validate action against whitelist
        if action not in self.ACTIONS_AUTORISEES:
            return HttpResponse("Action invalide", status=400)

        product = get_object_or_404(Product, uuid=product_uuid)
        stock = get_object_or_404(Stock, product=product, actif=True)

        # Conversion de la saisie (ex : 1,5 kg) en unité de base (1500 g).
        # L'unité cochée reste cochée dans l'écran renvoyé, même en cas d'erreur.
        # / Convert the typed quantity (e.g. 1.5 kg) into the base unit (1500 g).
        serializer_de_saisie = SaisieQuantiteStockSerializer(
            data=request.POST, context={"unite_du_stock": stock.unite}
        )
        saisie_valide = serializer_de_saisie.is_valid()
        unite_choisie = serializer_de_saisie.data.get("unite_choisie", "")
        if not saisie_valide:
            context = _build_stock_context(
                product,
                stock,
                erreur_feedback=_messages_d_erreur_du_serializer(serializer_de_saisie),
                unite_choisie=unite_choisie,
            )
            return render(request, "laboutik/partial/article_panel_stock.html", context)
        quantite_en_unite_de_base = serializer_de_saisie.validated_data[
            "quantite_en_unite_de_base"
        ]

        # L'ajustement utilise AjustementSerializer (stock_reel >= 0)
        # Les autres utilisent MouvementRapideSerializer (quantite >= 1)
        # / Adjustment uses AjustementSerializer (stock_reel >= 0)
        # Others use MouvementRapideSerializer (quantite >= 1)
        if action == "ajustement":
            from inventaire.serializers import AjustementSerializer

            # Le formulaire POS envoie "quantite" → on mappe vers "stock_reel"
            # / POS form sends "quantite" → map to "stock_reel"
            data_ajustement = {
                "stock_reel": quantite_en_unite_de_base,
                "motif": request.POST.get("motif", ""),
            }
            serializer = AjustementSerializer(data=data_ajustement)
        else:
            data_mouvement = {
                "quantite": quantite_en_unite_de_base,
                "motif": request.POST.get("motif", ""),
            }
            serializer = MouvementRapideSerializer(data=data_mouvement)

        if not serializer.is_valid():
            context = _build_stock_context(
                product,
                stock,
                erreur_feedback=_messages_d_erreur_du_serializer(serializer),
                unite_choisie=unite_choisie,
            )
            return render(request, "laboutik/partial/article_panel_stock.html", context)

        utilisateur = _operateur_de_la_caisse(request)
        motif = serializer.validated_data.get("motif", "")

        if action == "ajustement":
            # Ajustement : stock_reel = stock réel compté, le service calcule le delta
            # / Adjustment: stock_reel = real counted stock, service computes delta
            StockService.ajuster_inventaire(
                stock=stock,
                stock_reel=serializer.validated_data["stock_reel"],
                motif=motif,
                utilisateur=utilisateur,
            )
        else:
            type_mouvement = self.ACTION_TYPE_MAP[action]
            StockService.creer_mouvement(
                stock=stock,
                type_mouvement=type_mouvement,
                quantite=serializer.validated_data["quantite"],
                motif=motif,
                utilisateur=utilisateur,
            )

        stock.refresh_from_db()

        # Pas de broadcast ici : StockService.creer_mouvement / ajuster_inventaire
        # préviennent déjà toutes les caisses (inventaire/services.py).
        # / No broadcast here: StockService already notifies all POS terminals.

        # Message de feedback / Feedback message
        label_action = {
            "reception": _("Réception"),
            "perte": _("Perte"),
            "ajustement": _("Ajustement"),
        }
        quantite_lisible = _formater_stock_lisible(stock.quantite, stock.unite)
        message = f"{label_action[action]} effectuée. Stock : {quantite_lisible}"
        noter_dans_l_historique_de_l_admin(request, product, message)

        context = _build_stock_context(
            product, stock, message_feedback=message, unite_choisie=unite_choisie
        )
        response = render(request, "laboutik/partial/article_panel_stock.html", context)
        response["HX-Trigger"] = "stockUpdated"
        return response

    def toggle_bloquant(self, request, product_uuid):
        """
        POST — Bascule autoriser_vente_hors_stock sur le stock.
        / POST — Toggle autoriser_vente_hors_stock on stock.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        stock = get_object_or_404(Stock, product=product, actif=True)

        stock.autoriser_vente_hors_stock = not stock.autoriser_vente_hors_stock
        stock.save(update_fields=["autoriser_vente_hors_stock"])

        # Broadcast pour mettre à jour l'état bloquant sur les autres caisses
        # / Broadcast to update blocking state on other POS terminals
        broadcast_stock_update([donnees_badge_stock(stock)])

        etat_label = (
            _("autorisée") if stock.autoriser_vente_hors_stock else _("bloquée")
        )
        message = f"{_('Vente hors stock')} : {etat_label}"
        noter_dans_l_historique_de_l_admin(request, product, message)

        context = _build_stock_context(product, stock, message_feedback=message)
        response = render(request, "laboutik/partial/article_panel_stock.html", context)
        response["HX-Trigger"] = "stockUpdated"
        return response

    # --- Interrupteur « Suivre le stock » / Stock tracking switch ---------- #
    #
    # FLUX / FLOW :
    # - ON vers OFF : l'interrupteur ouvre un écran de confirmation (GET), qui
    #   explique les conséquences. « Arrêter le suivi » (POST) appelle
    #   StockService.desactiver_suivi : la quantité est figée, le journal gardé.
    # - OFF vers ON : l'interrupteur ouvre un écran de confirmation (GET) qui
    #   demande la quantité comptée.
    #   Stock désactivé : StockService.reprendre_suivi l'enregistre comme un
    #   ajustement. Pas de stock : unité et quantité de départ,
    #   StockService.creer_stock_initial crée le stock.
    # Les services préviennent toutes les caisses par WebSocket. La réponse
    # recharge aussi la grille de CETTE caisse (blocage en rupture, pastille).
    # / Switch flow: confirmation before OFF; counted quantity required for ON.

    def _contexte_stock_non_suivi(
        self,
        product,
        stock_du_produit,
        message_feedback=None,
        erreur_feedback=None,
        quantite_saisie="",
        unite_choisie=None,
        type_de_stock_choisi=None,
    ):
        """
        Contexte des deux écrans du OFF : l'écran Stock sur OFF, et l'écran de
        confirmation qui allume le suivi (quantité comptée).
        / Context of the OFF screen and of the ON confirmation screen.

        LOCALISATION : laboutik/views.py
        Gabarits : laboutik/templates/laboutik/partial/article_panel_stock_non_suivi.html
                   laboutik/templates/laboutik/partial/article_panel_stock_activer.html

        Reprendre : le type du stock existant est imposé.
        Commencer : le gérant choisit le type (unité, poids ou volume), comme dans
        l'admin. Le choix g/kg ou cl/L ne se fait que sur le champ quantité.
        / Resume: the existing type is fixed. Start: unit, weight or volume.

        :param stock_du_produit: le Stock désactivé, ou None si l'article n'en a pas
        :param quantite_saisie: la saisie à remettre dans le champ
        :param unite_choisie: l'unité de saisie à cocher (g, kg, cl, L).
            None = l'unité de base.
        :param type_de_stock_choisi: "UN", "GR" ou "CL" (commencer seulement).
            Une valeur inconnue ou absente donne « Unité ».
        """
        types_de_stock = []
        if stock_du_produit is not None:
            unite_du_stock = stock_du_produit.unite
            derniere_quantite_lisible = _formater_stock_lisible(
                stock_du_produit.quantite, stock_du_produit.unite
            )
            url_du_formulaire = (
                f"/laboutik/article-panel/{product.uuid}/stock/suivi/reprendre/"
            )
        else:
            # La valeur vient d'un paramètre d'URL : seule une valeur de la liste
            # est retenue, sinon « Unité ». Le POST est validé par
            # PanneauQuantiteCompteeSerializer.
            # / URL parameter: only a listed value is kept, otherwise "Unit".
            unite_du_stock = UniteStock.UN
            if type_de_stock_choisi in TYPES_DE_STOCK_DU_PANNEAU:
                unite_du_stock = type_de_stock_choisi
            # Libellés du modèle (Unité, Poids, Volume), les mêmes que dans l'admin.
            # / Model labels, the same as in the admin.
            for code_du_type in TYPES_DE_STOCK_DU_PANNEAU:
                types_de_stock.append(
                    {"code": code_du_type, "libelle": UniteStock(code_du_type).label}
                )
            derniere_quantite_lisible = ""
            url_du_formulaire = (
                f"/laboutik/article-panel/{product.uuid}/stock/suivi/commencer/"
            )

        # Unités de saisie de la quantité : g/kg, cl/L, ou aucune pour des pièces.
        # / Quantity input units: g/kg, cl/L, or none for pieces.
        choix_des_unites = list(
            UNITES_DE_SAISIE_PAR_UNITE_DE_STOCK.get(unite_du_stock, {})
        )
        if choix_des_unites and unite_choisie not in choix_des_unites:
            unite_choisie = choix_des_unites[0]

        return {
            "product": product,
            "stock": stock_du_produit,
            "derniere_quantite_lisible": derniere_quantite_lisible,
            "types_de_stock": types_de_stock,
            "unite_du_stock": unite_du_stock,
            "choix_des_unites": choix_des_unites,
            "unite_choisie": unite_choisie,
            "quantite_saisie": quantite_saisie,
            "url_du_formulaire": url_du_formulaire,
            "url_retour": f"/laboutik/article-panel/{product.uuid}/stock/",
            "message_feedback": message_feedback,
            "erreur_feedback": erreur_feedback,
        }

    def stock_suivi_arreter_confirmation(self, request, product_uuid):
        """
        GET — Écran de confirmation avant d'arrêter le suivi du stock.
        Il liste les conséquences, avec la quantité qui sera figée.
        / GET — Confirmation screen before stopping stock tracking.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        stock = get_object_or_404(Stock, product=product, actif=True)
        context = {
            "product": product,
            "quantite_lisible": _formater_stock_lisible(stock.quantite, stock.unite),
            "url_retour": f"/laboutik/article-panel/{product.uuid}/stock/",
        }
        return render(
            request, "laboutik/partial/article_panel_stock_arreter.html", context
        )

    def stock_suivi_arreter(self, request, product_uuid):
        """
        POST — Arrête le suivi du stock (interrupteur sur OFF).
        Aucun mouvement : la quantité reste figée, le journal est gardé.
        / POST — Stops stock tracking. No movement, quantity frozen.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        stock = get_object_or_404(Stock, product=product, actif=True)

        StockService.desactiver_suivi(stock)

        context = self._contexte_stock_non_suivi(
            product, stock, message_feedback=_("Suivi du stock arrêté.")
        )
        return self._repondre_avec_rechargement_de_la_grille(
            request, "laboutik/partial/article_panel_stock_non_suivi.html", context
        )

    def stock_suivi_activer_formulaire(self, request, product_uuid):
        """
        GET — Écran de confirmation avant d'allumer le suivi : la quantité comptée.
        Ouvert par l'interrupteur sur OFF. Un stock déjà suivi n'a rien à allumer : 404.
        / GET — Confirmation screen before switching tracking on.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        stock_du_produit = Stock.objects.filter(product=product).first()
        if stock_du_produit is not None and stock_du_produit.actif:
            raise Http404

        # Changer le type (unité, poids, volume) recharge cet écran avec les
        # valeurs du formulaire en paramètres : la saisie est gardée.
        # / Changing the type reloads this screen with the form values: input kept.
        context = self._contexte_stock_non_suivi(
            product,
            stock_du_produit,
            quantite_saisie=request.GET.get("quantite", ""),
            unite_choisie=request.GET.get("unite_choisie"),
            type_de_stock_choisi=request.GET.get("unite_du_stock"),
        )
        return render(
            request, "laboutik/partial/article_panel_stock_activer.html", context
        )

    def stock_suivi_reprendre(self, request, product_uuid):
        """
        POST — Reprend le suivi d'un stock désactivé, avec la quantité comptée.
        / POST — Resumes tracking of a deactivated stock, with the counted quantity.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        stock = get_object_or_404(Stock, product=product, actif=False)

        serializer = PanneauQuantiteCompteeSerializer(
            data=request.POST, context={"unite_du_stock": stock.unite}
        )
        if not serializer.is_valid():
            context = self._contexte_stock_non_suivi(
                product,
                stock,
                erreur_feedback=_messages_d_erreur_du_serializer(serializer),
                quantite_saisie=request.POST.get("quantite", ""),
                unite_choisie=request.POST.get("unite_choisie"),
            )
            return render(
                request, "laboutik/partial/article_panel_stock_activer.html", context
            )

        StockService.reprendre_suivi(
            stock,
            quantite_comptee=serializer.validated_data["quantite_comptee"],
            utilisateur=_operateur_de_la_caisse(request),
        )
        stock.refresh_from_db()

        context = _build_stock_context(
            product,
            stock,
            message_feedback=_("Suivi du stock repris."),
            unite_choisie=request.POST.get("unite_choisie"),
        )
        return self._repondre_avec_rechargement_de_la_grille(
            request, "laboutik/partial/article_panel_stock.html", context
        )

    def stock_suivi_commencer(self, request, product_uuid):
        """
        POST — Commence le suivi d'un article qui n'a pas de stock.
        Le type coché (unité, poids, volume) donne l'unité du stock ; la quantité est
        la quantité de départ, saisie en g/kg ou cl/L selon le type.
        / POST — Starts tracking an article without stock.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)

        # Un article a au plus un stock (OneToOne). S'il en a déjà un, c'est
        # l'écran « Reprendre » ou l'écran ON qui s'applique, pas celui-ci.
        # / An article has at most one stock: this route is for articles without.
        if Stock.objects.filter(product=product).exists():
            raise Http404

        serializer = PanneauQuantiteCompteeSerializer(data=request.POST, context={})
        if not serializer.is_valid():
            context = self._contexte_stock_non_suivi(
                product,
                None,
                erreur_feedback=_messages_d_erreur_du_serializer(serializer),
                quantite_saisie=request.POST.get("quantite", ""),
                unite_choisie=request.POST.get("unite_choisie"),
                type_de_stock_choisi=request.POST.get("unite_du_stock"),
            )
            return render(
                request, "laboutik/partial/article_panel_stock_activer.html", context
            )

        stock = StockService.creer_stock_initial(
            product=product,
            unite=serializer.validated_data["unite_du_stock"],
            quantite_initiale=serializer.validated_data["quantite_comptee"],
            utilisateur=_operateur_de_la_caisse(request),
        )

        context = _build_stock_context(
            product,
            stock,
            message_feedback=_("Suivi du stock commencé."),
            unite_choisie=request.POST.get("unite_choisie"),
        )
        return self._repondre_avec_rechargement_de_la_grille(
            request, "laboutik/partial/article_panel_stock.html", context
        )

    # ------------------------------------------------------------------- #
    #  Écrans du mode gérant : catégorie, points de vente, tarifs,         #
    #  apparence. Chaque écran est un partial du panneau (#article-panel). #
    #  Manager mode screens: category, points of sale, prices, appearance. #
    # ------------------------------------------------------------------- #
    #
    # FLUX D'UNE MODIFICATION / FLOW OF A CHANGE :
    # 1. Le gérant appuie sur un bouton de l'écran (hx-post).
    # 2. La méthode vérifie le mode gérant, valide avec un serializer,
    #    enregistre, puis renvoie le même écran avec un message.
    # 3. L'en-tête HX-Trigger « articleModifieDepuisLePanneau » demande à
    #    articles.js de recharger la grille d'articles et les catégories
    #    de CETTE caisse.
    # 4. Les AUTRES caisses du lieu reçoivent un message WebSocket
    #    (prevenir_les_caisses_que_les_articles_ont_change, wsocket/broadcast.py) :
    #    chacune se recharge dès qu'elle est libre (panier vide, rien d'ouvert).
    # / This POS reloads through HX-Trigger; the others through a WebSocket message.

    def _verifier_mode_gerant(self, request):
        """
        Refuse la requête si le responsable de la caisse n'est pas en mode gérant.
        Sans mode gérant, la caisse ne propose pas le mode édition : seule une
        requête forgée arrive ici. Le mode gérant est LU EN BASE, jamais envoyé par le
        navigateur.
        / Refuses the request outside manager mode (read from the database).
        """
        if not _responsable_en_mode_gerant(request):
            raise PermissionDenied(_("Réservé au mode gérant."))

    def _repondre_avec_rechargement_de_la_grille(self, request, template_name, context):
        """
        Rend l'écran, demande à la caisse de recharger ses tuiles, et note la
        modification dans l'historique admin de l'article (bouton « Historique »
        de sa fiche, laboutik/historique_admin.py).
        / Renders the screen, asks the POS to reload, logs into the admin history.

        Appelée seulement APRÈS un enregistrement réussi. Le message de
        l'historique est context["message_pour_l_historique"] s'il existe (plus
        précis : « avant → après »), sinon le message affiché au gérant.
        / Called only after a successful save.
        """
        message_pour_l_historique = context.get(
            "message_pour_l_historique"
        ) or context.get("message_feedback")
        noter_dans_l_historique_de_l_admin(
            request, context["product"], str(message_pour_l_historique)
        )
        # Les autres caisses du lieu se rechargeront dès qu'elles seront libres
        # (chantier 05, wsocket/broadcast.py). / Other terminals reload when free.
        prevenir_les_caisses_que_les_articles_ont_change()
        response = render(request, template_name, context)
        response["HX-Trigger"] = "articleModifieDepuisLePanneau"
        return response

    # --- Catégorie / Category -------------------------------------------- #

    def _contexte_categorie(self, product, message_feedback=None, erreur_feedback=None):
        """
        Contexte de l'écran « Catégorie » : les catégories proposées par le panneau,
        dans l'ordre d'affichage de la caisse (voir `categories_proposees_dans_le_panneau`).
        / Context of the "Category" screen: the categories offered by the panel.

        LOCALISATION : laboutik/views.py
        Gabarit : laboutik/templates/laboutik/partial/article_panel_categorie.html
        """
        return {
            "product": product,
            "categories": categories_proposees_dans_le_panneau(),
            "message_feedback": message_feedback,
            "erreur_feedback": erreur_feedback,
        }

    def categorie_detail(self, request, product_uuid):
        """
        GET — Liste des catégories, la catégorie actuelle est cochée.
        / GET — Category list, the current one is checked.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        context = self._contexte_categorie(product)
        return render(request, "laboutik/partial/article_panel_categorie.html", context)

    def categorie_choisir(self, request, product_uuid):
        """
        POST — Change la catégorie de l'article. Vide = sans catégorie.
        / POST — Changes the article category. Empty = no category.

        TVA : si la nouvelle catégorie a une TVA différente de celle de l'article,
        rien n'est enregistré au premier POST. L'écran de confirmation
        (article_panel_categorie_tva.html) demande au gérant de prendre la TVA de
        la catégorie, ou de garder celle de l'article ; sa réponse revient dans
        un second POST (tva_de_la_categorie). Une catégorie sans TVA ne pose pas
        la question : l'article garde la sienne. La vente prend toujours la TVA
        de l'ARTICLE (taux_de_tva_du_produit), jamais celle de la catégorie.
        / VAT: if the new category's VAT differs, a confirmation screen asks to
        take it or keep the article's; the answer comes in a second POST.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(
            Product.objects.select_related("tva"), uuid=product_uuid
        )

        serializer = PanneauArticleCategorieSerializer(data=request.POST)
        if not serializer.is_valid():
            context = self._contexte_categorie(
                product, erreur_feedback=_messages_d_erreur_du_serializer(serializer)
            )
            return render(
                request, "laboutik/partial/article_panel_categorie.html", context
            )

        nouvelle_categorie = serializer.validated_data["categorie"]
        choix_de_la_tva = serializer.validated_data.get("tva_de_la_categorie")
        la_tva_de_la_categorie_differe = (
            nouvelle_categorie is not None
            and nouvelle_categorie.tva_id is not None
            and nouvelle_categorie.tva_id != product.tva_id
        )

        # TVA différente et pas encore de réponse : on pose la question.
        # / Different VAT and no answer yet: ask.
        if la_tva_de_la_categorie_differe and choix_de_la_tva is None:
            context = {
                "product": product,
                "nouvelle_categorie": nouvelle_categorie,
                "url_retour": f"/laboutik/article-panel/{product.uuid}/categorie/",
            }
            return render(
                request, "laboutik/partial/article_panel_categorie_tva.html", context
            )

        # Pour l'historique : la catégorie et la TVA AVANT le changement.
        # / For the history: category and VAT BEFORE the change.
        nom_de_l_ancienne_categorie = (
            product.categorie_pos.name if product.categorie_pos else _("aucune")
        )
        ancienne_tva_lisible = (
            floatformat(product.tva.tva_rate, "-2") if product.tva else _("aucune")
        )

        product.categorie_pos = nouvelle_categorie
        champs_modifies = ["categorie_pos"]
        l_article_prend_la_tva_de_la_categorie = (
            la_tva_de_la_categorie_differe
            and choix_de_la_tva == PanneauArticleCategorieSerializer.TVA_PRENDRE
        )
        if l_article_prend_la_tva_de_la_categorie:
            product.tva = nouvelle_categorie.tva
            champs_modifies.append("tva")
        product.save(update_fields=champs_modifies)

        if nouvelle_categorie is None:
            message = _("Catégorie : aucune")
        else:
            message = _("Catégorie : %(nom)s") % {"nom": nouvelle_categorie.name}
        if l_article_prend_la_tva_de_la_categorie:
            message = message + " · " + _("TVA %(taux)s %%") % {
                "taux": floatformat(product.tva.tva_rate, "-2")
            }

        context = self._contexte_categorie(product, message_feedback=message)
        nom_de_la_nouvelle_categorie = (
            nouvelle_categorie.name if nouvelle_categorie else _("aucune")
        )
        message_pour_l_historique = _("catégorie : %(avant)s → %(apres)s") % {
            "avant": nom_de_l_ancienne_categorie,
            "apres": nom_de_la_nouvelle_categorie,
        }
        if l_article_prend_la_tva_de_la_categorie:
            message_pour_l_historique += " ; " + _(
                "TVA : %(avant)s → %(apres)s %%"
            ) % {
                "avant": ancienne_tva_lisible,
                "apres": floatformat(product.tva.tva_rate, "-2"),
            }
        context["message_pour_l_historique"] = message_pour_l_historique
        return self._repondre_avec_rechargement_de_la_grille(
            request, "laboutik/partial/article_panel_categorie.html", context
        )

    def _contexte_categorie_nouvelle(self, product, valeurs_saisies, erreur_feedback=None):
        """
        Contexte du formulaire « Nouvelle catégorie » : valeurs saisies, palette
        pastel et icônes de l'admin.
        / Context of the "New category" form.

        LOCALISATION : laboutik/views.py
        Gabarit : laboutik/templates/laboutik/partial/article_panel_categorie_nouvelle.html
        """
        # Import local : Administration importe laboutik.views (import circulaire).
        # / Local import: circular import.
        from Administration.admin.products import ICON_POS, PALETTE_PASTEL_CAISSE

        return {
            "product": product,
            "valeurs_saisies": valeurs_saisies,
            "groupes_de_couleurs": PALETTE_PASTEL_CAISSE,
            "icones": ICON_POS,
            "url_retour": f"/laboutik/article-panel/{product.uuid}/categorie/",
            "erreur_feedback": erreur_feedback,
        }

    def categorie_nouvelle_formulaire(self, request, product_uuid):
        """
        GET — Formulaire vide « Nouvelle catégorie ».
        / GET — Empty "New category" form.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        valeurs_par_defaut = {"name": "", "couleur_fond": "", "icon": ""}
        context = self._contexte_categorie_nouvelle(product, valeurs_par_defaut)
        return render(
            request, "laboutik/partial/article_panel_categorie_nouvelle.html", context
        )

    def categorie_nouvelle(self, request, product_uuid):
        """
        POST — Crée une catégorie et la donne à l'article.
        La catégorie se place en dernier dans la colonne des catégories (le plus
        grand poid_liste + 1). Le texte des boutons est foncé sur pastel, comme
        dans l'admin (couleur_de_texte_pour_un_fond_pastel).
        / POST — Creates a category, gives it to the article, placed last.
        """
        from Administration.admin.products import couleur_de_texte_pour_un_fond_pastel

        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)

        serializer = PanneauArticleNouvelleCategorieSerializer(data=request.POST)
        if not serializer.is_valid():
            context = self._contexte_categorie_nouvelle(
                product,
                valeurs_saisies=serializer.data,
                erreur_feedback=_messages_d_erreur_du_serializer(serializer),
            )
            return render(
                request, "laboutik/partial/article_panel_categorie_nouvelle.html", context
            )

        couleur_de_fond = serializer.validated_data["couleur_fond"]
        with db_transaction.atomic():
            plus_grand_ordre = CategorieProduct.objects.aggregate(
                plus_grand=Max("poid_liste")
            )["plus_grand"]
            ordre_de_la_nouvelle_categorie = (plus_grand_ordre or 0) + 1

            nouvelle_categorie = CategorieProduct.objects.create(
                name=serializer.validated_data["name"],
                couleur_fond=couleur_de_fond or None,
                couleur_texte=couleur_de_texte_pour_un_fond_pastel(couleur_de_fond, None),
                icon=serializer.validated_data["icon"] or None,
                poid_liste=ordre_de_la_nouvelle_categorie,
            )
            product.categorie_pos = nouvelle_categorie
            product.save(update_fields=["categorie_pos"])

        message = _("Catégorie « %(nom)s » créée") % {"nom": nouvelle_categorie.name}
        noter_dans_l_historique_de_l_admin(
            request,
            nouvelle_categorie,
            _("créée pour l'article « %(article)s »") % {"article": product.name},
            action=AJOUT,
        )
        context = self._contexte_categorie(product, message_feedback=message)
        return self._repondre_avec_rechargement_de_la_grille(
            request, "laboutik/partial/article_panel_categorie.html", context
        )

    # --- Points de vente / Points of sale -------------------------------- #

    def _points_de_vente_du_responsable(self, request):
        """
        Les points de vente visibles que le responsable de la caisse peut ouvrir.
        Les points de vente masqués sont aussi cachés de l'écran de choix de la caisse.
        INDISPENSABLE dans point_de_vente_basculer() : ce queryset VALIDE l'UUID
        posté. Un gérant ne modifie jamais un point de vente qu'il ne peut pas ouvrir.
        / Visible points of sale the manager may open. Also validates the posted UUID.
        """
        responsable = responsable_de_la_session(request)
        return responsable.points_de_vente.filter(hidden=False).order_by(
            "poid_liste", "name"
        )

    def _contexte_points_de_vente(self, request, product, message_feedback=None):
        """
        Contexte de l'écran « Points de vente » : une ligne par point de vente que
        le responsable peut ouvrir, avec « l'article y est-il vendu ? ».
        / Context of the "Points of sale" screen: one row per point of sale of the manager.

        LOCALISATION : laboutik/views.py
        Gabarit : laboutik/templates/laboutik/partial/article_panel_points_de_vente.html
        """
        points_de_vente_visibles = self._points_de_vente_du_responsable(request)
        uuids_des_points_de_vente_de_l_article = set(
            product.points_de_vente.values_list("uuid", flat=True)
        )

        lignes_points_de_vente = []
        for point_de_vente in points_de_vente_visibles:
            lignes_points_de_vente.append(
                {
                    "point_de_vente": point_de_vente,
                    "contient_l_article": point_de_vente.uuid
                    in uuids_des_points_de_vente_de_l_article,
                }
            )

        return {
            "product": product,
            "lignes_points_de_vente": lignes_points_de_vente,
            "message_feedback": message_feedback,
        }

    def points_de_vente_detail(self, request, product_uuid):
        """
        GET — Les points de vente, avec un interrupteur oui/non pour chacun.
        / GET — Points of sale, each with an on/off switch.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        context = self._contexte_points_de_vente(request, product)
        return render(
            request, "laboutik/partial/article_panel_points_de_vente.html", context
        )

    def point_de_vente_basculer(self, request, product_uuid, pdv_uuid):
        """
        POST — Ajoute l'article au point de vente, ou l'en retire s'il y est.
        / POST — Adds the article to the point of sale, or removes it.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        point_de_vente = get_object_or_404(
            self._points_de_vente_du_responsable(request), uuid=pdv_uuid
        )

        l_article_y_est_deja = point_de_vente.products.filter(uuid=product.uuid).exists()
        if l_article_y_est_deja:
            point_de_vente.products.remove(product)
            message = _("Retiré de « %(nom)s »") % {"nom": point_de_vente.name}
        else:
            point_de_vente.products.add(product)
            message = _("Ajouté à « %(nom)s »") % {"nom": point_de_vente.name}

        context = self._contexte_points_de_vente(
            request, product, message_feedback=message
        )
        return self._repondre_avec_rechargement_de_la_grille(
            request, "laboutik/partial/article_panel_points_de_vente.html", context
        )

    def _contexte_point_de_vente_nouveau(
        self, product, valeurs_saisies, erreur_feedback=None
    ):
        """
        Contexte du formulaire « Nouveau point de vente » : valeurs saisies,
        types proposés et icônes de l'admin.
        / Context of the "New point of sale" form.

        LOCALISATION : laboutik/views.py
        Gabarit : laboutik/templates/laboutik/partial/article_panel_point_de_vente_nouveau.html
        """
        # Import local : Administration importe laboutik.views (import circulaire).
        # / Local import: circular import.
        from Administration.admin.products import ICON_POS

        return {
            "product": product,
            "valeurs_saisies": valeurs_saisies,
            "type_direct": PointDeVente.DIRECT,
            "type_billetterie": PointDeVente.BILLETTERIE,
            "icones": ICON_POS,
            "url_retour": f"/laboutik/article-panel/{product.uuid}/points-de-vente/",
            "erreur_feedback": erreur_feedback,
        }

    def point_de_vente_nouveau_formulaire(self, request, product_uuid):
        """
        GET — Formulaire « Nouveau point de vente », avec les valeurs par défaut
        du modèle : Direct, espèces et carte bancaire oui, chèque non.
        / GET — "New point of sale" form with the model defaults.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        valeurs_par_defaut = {
            "name": "",
            "comportement": PointDeVente.DIRECT,
            "accepte_especes": True,
            "accepte_carte_bancaire": True,
            "accepte_cheque": False,
            "icon": "",
        }
        context = self._contexte_point_de_vente_nouveau(product, valeurs_par_defaut)
        return render(
            request, "laboutik/partial/article_panel_point_de_vente_nouveau.html", context
        )

    def point_de_vente_nouveau(self, request, product_uuid):
        """
        POST — Crée un point de vente visible, y ajoute l'article, et le donne au
        responsable de la caisse. INDISPENSABLE : sans ce dernier ajout, aucun
        responsable ne pourrait ouvrir le point de vente. Les autres responsables
        y accèdent quand on le leur donne dans l'administration.
        Le point de vente se place en dernier (le plus grand poid_liste + 1).
        / POST — Creates a visible point of sale, adds the article, gives it to the
        current manager (otherwise nobody could open it). Placed last.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)

        serializer = PanneauArticleNouveauPointDeVenteSerializer(data=request.POST)
        if not serializer.is_valid():
            context = self._contexte_point_de_vente_nouveau(
                product,
                valeurs_saisies=serializer.data,
                erreur_feedback=_messages_d_erreur_du_serializer(serializer),
            )
            return render(
                request,
                "laboutik/partial/article_panel_point_de_vente_nouveau.html",
                context,
            )

        donnees = serializer.validated_data
        responsable = responsable_de_la_session(request)
        with db_transaction.atomic():
            plus_grand_ordre = PointDeVente.objects.aggregate(
                plus_grand=Max("poid_liste")
            )["plus_grand"]
            ordre_du_nouveau_point_de_vente = (plus_grand_ordre or 0) + 1

            nouveau_point_de_vente = PointDeVente.objects.create(
                name=donnees["name"],
                icon=donnees["icon"] or None,
                comportement=donnees["comportement"],
                accepte_especes=donnees["accepte_especes"],
                accepte_carte_bancaire=donnees["accepte_carte_bancaire"],
                accepte_cheque=donnees["accepte_cheque"],
                hidden=False,
                poid_liste=ordre_du_nouveau_point_de_vente,
            )
            nouveau_point_de_vente.products.add(product)
            responsable.points_de_vente.add(nouveau_point_de_vente)

        message = _("Point de vente « %(nom)s » créé") % {
            "nom": nouveau_point_de_vente.name
        }
        noter_dans_l_historique_de_l_admin(
            request,
            nouveau_point_de_vente,
            _("créé avec l'article « %(article)s »") % {"article": product.name},
            action=AJOUT,
        )
        noter_dans_l_historique_de_l_admin(request, product, message)
        context = self._contexte_points_de_vente(
            request, product, message_feedback=message
        )
        return render(
            request, "laboutik/partial/article_panel_points_de_vente.html", context
        )

    # --- Tarifs / Prices -------------------------------------------------- #

    def _l_article_se_vend_au_poids_ou_au_volume(self, product):
        """
        Vrai si un nouveau tarif de cet article doit être au poids ou au volume
        (Price.poids_mesure : prix au kg ou au litre, quantité saisie à la vente).
        / True if a new price of this article must be per kg or per litre.

        - un fût (Product.FUT) se vend toujours au volume : l'admin force
          poids_mesure sur tous ses tarifs (FutProductAdmin.save_related) ;
        - sinon, l'article a déjà un tarif au poids ou au volume (non archivé).
        / A keg always; otherwise when the article already has such a price.
        """
        if product.categorie_article == Product.FUT:
            return True
        return product.prices.filter(poids_mesure=True, archived=False).exists()

    def _suffixe_poids_mesure(self, product):
        """
        « /L » si le stock de l'article est en centilitres, sinon « /kg ».
        Même règle que la tuile (_construire_donnees_articles) : sans stock, kg.
        / "/L" for a centilitre stock, else "/kg" (same rule as the tile).
        """
        stock_de_l_article = Stock.objects.filter(product=product).first()
        if stock_de_l_article is not None and stock_de_l_article.unite == "CL":
            return "/L"
        return "/kg"

    def _contexte_tarifs(
        self,
        product,
        message_feedback=None,
        erreur_feedback=None,
        tarif_en_erreur=None,
        nouveau_tarif_en_erreur=False,
    ):
        """
        Contexte de l'écran « Tarifs » : les tarifs que la tuile de caisse propose,
        chacun avec son unité (€, points, temps) et son suffixe /kg ou /L.
        / Context of the "Prices" screen: the prices the POS tile offers.

        LOCALISATION : laboutik/views.py
        Gabarit : laboutik/templates/laboutik/partial/article_panel_tarifs.html

        Même filtre que la tuile (_tarifs_vendables_a_la_caisse) : un tarif fait
        pour la vente en ligne (récurrent, validation manuelle, non publié) ne se
        modifie pas depuis la caisse.
        / Same filter as the tile: online-only prices are not editable from the POS.
        """
        tarifs_actifs = _tarifs_vendables_a_la_caisse().filter(
            product=product, archived=False
        )

        # Un tarif au poids ou au volume est un prix au kg ou au litre.
        # L'unité vient du stock de l'article (GR → kg, CL → L).
        # / A weight/volume price is per kg or per litre, from the stock unit.
        suffixe_poids_mesure = self._suffixe_poids_mesure(product)

        lignes_tarifs = []
        for tarif in tarifs_actifs:
            suffixe = ""
            if tarif.poids_mesure:
                suffixe = suffixe_poids_mesure
            lignes_tarifs.append(
                {
                    "tarif": tarif,
                    "unite": _unite_du_tarif(tarif),
                    "suffixe": suffixe,
                }
            )

        return {
            "product": product,
            "lignes_tarifs": lignes_tarifs,
            "message_feedback": message_feedback,
            "erreur_feedback": erreur_feedback,
            "tarif_en_erreur": tarif_en_erreur,
            "nouveau_tarif_en_erreur": nouveau_tarif_en_erreur,
            # Le formulaire « Nouveau tarif » : €/L ou €/kg et pas de prix libre
            # pour un article vendu au poids ou au volume.
            # / New price form: €/L or €/kg and no open price for such articles.
            "nouveau_tarif_au_poids_ou_au_volume": (
                self._l_article_se_vend_au_poids_ou_au_volume(product)
            ),
            "suffixe_poids_mesure": suffixe_poids_mesure,
        }

    def tarifs_detail(self, request, product_uuid):
        """
        GET — Les tarifs actifs de l'article, chacun avec son champ montant.
        / GET — The article's active prices, each with its amount field.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        context = self._contexte_tarifs(product)
        return render(request, "laboutik/partial/article_panel_tarifs.html", context)

    def tarif_modifier(self, request, product_uuid, price_uuid):
        """
        POST — Change le montant d'un tarif.
        Les ventes passées gardent leur prix : chaque ligne de vente porte son
        propre montant. Créer ou archiver un tarif reste dans l'admin.
        / POST — Changes a price amount. Past sales keep their own amount.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        # Même filtre que l'écran : seul un tarif vendu en caisse se modifie ici.
        # / Same filter as the screen: only a POS-sold price is editable here.
        tarifs_modifiables = _tarifs_vendables_a_la_caisse().filter(
            product=product, archived=False
        )
        tarif = get_object_or_404(tarifs_modifiables, uuid=price_uuid)

        serializer = PanneauArticleTarifSerializer(data=request.POST)
        if not serializer.is_valid():
            context = self._contexte_tarifs(
                product,
                erreur_feedback=_messages_d_erreur_du_serializer(serializer),
                tarif_en_erreur=tarif,
            )
            return render(request, "laboutik/partial/article_panel_tarifs.html", context)

        ancien_prix_lisible = f"{tarif.prix:.2f}".replace(".", ",")
        tarif.prix = serializer.validated_data["prix"]
        tarif.save(update_fields=["prix"])

        message = _("Tarif « %(nom)s » : %(prix)s %(unite)s") % {
            "nom": tarif.name,
            "prix": f"{tarif.prix:.2f}".replace(".", ","),
            "unite": _unite_du_tarif(tarif),
        }
        context = self._contexte_tarifs(product, message_feedback=message)
        context["message_pour_l_historique"] = _(
            "tarif « %(nom)s » : %(avant)s → %(apres)s %(unite)s"
        ) % {
            "nom": tarif.name,
            "avant": ancien_prix_lisible,
            "apres": f"{tarif.prix:.2f}".replace(".", ","),
            "unite": _unite_du_tarif(tarif),
        }
        return self._repondre_avec_rechargement_de_la_grille(
            request, "laboutik/partial/article_panel_tarifs.html", context
        )

    def tarif_creer(self, request, product_uuid):
        """
        POST — Crée un tarif en euros : un montant, et « prix libre » oui/non.
        / POST — Creates a euro price: an amount and "open price" yes/no.

        Le nom est fabriqué : « 3,50 € », ou « Prix libre » (le montant est alors
        le minimum). Le tarif est publié, en euros, sans contenance : exactement
        ce que _tarifs_vendables_a_la_caisse() vend, il apparaît donc sur la
        tuile. Il se place après les tarifs existants (plus grand « order » + 1).
        Le reste (nom, points, contenance...) : dans l'administration.
        / The name is built; the price is published, in euros, placed last.

        ARTICLE AU POIDS OU AU VOLUME (_l_article_se_vend_au_poids_ou_au_volume) :
        le tarif créé est un prix au kg ou au litre (poids_mesure=True), nommé
        « 3,50 €/L ». Le serveur le décide, pas le formulaire. Il refuse le prix
        libre, comme l'admin (PriceInlineChangeForm.clean) : la caisse ne sait
        pas demander à la fois un poids et un montant.
        / Weight/volume article: per-kg or per-litre price; open price refused.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)

        serializer = PanneauArticleNouveauTarifSerializer(data=request.POST)
        if not serializer.is_valid():
            context = self._contexte_tarifs(
                product,
                erreur_feedback=_messages_d_erreur_du_serializer(serializer),
                nouveau_tarif_en_erreur=True,
            )
            return render(request, "laboutik/partial/article_panel_tarifs.html", context)

        prix_saisi = serializer.validated_data["prix"]
        est_un_prix_libre = serializer.validated_data["free_price"]
        est_au_poids_ou_au_volume = self._l_article_se_vend_au_poids_ou_au_volume(
            product
        )
        if est_au_poids_ou_au_volume and est_un_prix_libre:
            context = self._contexte_tarifs(
                product,
                erreur_feedback=_(
                    "Un tarif au poids ou au volume ne peut pas être en prix libre."
                ),
                nouveau_tarif_en_erreur=True,
            )
            return render(request, "laboutik/partial/article_panel_tarifs.html", context)

        prix_lisible = f"{prix_saisi:.2f}".replace(".", ",")
        if est_au_poids_ou_au_volume:
            nom_du_tarif = f"{prix_lisible} €{self._suffixe_poids_mesure(product)}"
        elif est_un_prix_libre:
            nom_du_tarif = _("Prix libre")
        else:
            nom_du_tarif = f"{prix_lisible} €"

        with db_transaction.atomic():
            plus_grand_ordre = product.prices.aggregate(plus_grand=Max("order"))[
                "plus_grand"
            ]
            ordre_du_nouveau_tarif = (plus_grand_ordre or 0) + 1
            nouveau_tarif = Price.objects.create(
                product=product,
                name=nom_du_tarif,
                prix=prix_saisi,
                free_price=est_un_prix_libre,
                poids_mesure=est_au_poids_ou_au_volume,
                order=ordre_du_nouveau_tarif,
            )

        if est_un_prix_libre:
            message = _("Tarif « %(nom)s » créé : %(prix)s € minimum") % {
                "nom": nouveau_tarif.name,
                "prix": prix_lisible,
            }
        else:
            message = _("Tarif « %(nom)s » créé") % {"nom": nouveau_tarif.name}
        context = self._contexte_tarifs(product, message_feedback=message)
        return self._repondre_avec_rechargement_de_la_grille(
            request, "laboutik/partial/article_panel_tarifs.html", context
        )

    # --- Apparence / Appearance ------------------------------------------ #

    def _contexte_apparence(self, product, message_feedback=None, erreur_feedback=None):
        """
        Contexte de l'écran « Apparence » : aperçu de la tuile, valeurs actuelles,
        palette pastel et icônes de l'admin.
        / Context of the "Appearance" screen: tile preview, current values, palette.

        LOCALISATION : laboutik/views.py
        Gabarit : laboutik/templates/laboutik/partial/article_panel_apparence.html
        """
        # Mêmes choix que la fiche article de l'admin : palette pastel et icônes.
        # Import local : Administration importe laboutik.views (import circulaire).
        # / Same choices as the admin item form. Local import: circular import.
        from Administration.admin.products import ICON_POS, PALETTE_PASTEL_CAISSE

        categorie = product.categorie_pos

        # Aperçu de la tuile : couleur de l'article, sinon celle de la catégorie,
        # sinon la couleur par défaut de _construire_donnees_articles().
        # INDISPENSABLE : le défaut s'applique aussi à une catégorie SANS couleur
        # (champ vide). Sinon le gabarit écrit « None » dans le style et dans le
        # sélecteur libre, qui retombe sur du noir.
        # / Article color, else category color, else default (also for a category
        # / without color: otherwise "None" ends up in the style and color picker).
        couleur_fond_de_la_categorie = categorie.couleur_fond if categorie else None
        couleur_texte_de_la_categorie = categorie.couleur_texte if categorie else None
        couleur_fond_affichee = (
            product.couleur_fond_pos or couleur_fond_de_la_categorie or "#17a2b8"
        )
        couleur_texte_affichee = (
            product.couleur_texte_pos or couleur_texte_de_la_categorie or "#333333"
        )
        icone_affichee = product.icon_pos or (categorie.icon if categorie else "") or ""

        return {
            "product": product,
            "couleur_fond_actuelle": (product.couleur_fond_pos or "").lower(),
            "icone_actuelle": product.icon_pos or "",
            "couleur_fond_affichee": couleur_fond_affichee,
            "couleur_texte_affichee": couleur_texte_affichee,
            "icone_affichee": icone_affichee,
            "groupes_de_couleurs": PALETTE_PASTEL_CAISSE,
            "icones": ICON_POS,
            "message_feedback": message_feedback,
            "erreur_feedback": erreur_feedback,
        }

    def apparence_detail(self, request, product_uuid):
        """
        GET — Aperçu de la tuile, pastilles de couleur, couleur libre, icônes.
        / GET — Tile preview, color swatches, free color, icons.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)
        context = self._contexte_apparence(product)
        return render(request, "laboutik/partial/article_panel_apparence.html", context)

    def apparence_couleur(self, request, product_uuid):
        """
        POST — Change les couleurs de la tuile.
        - Pastille : seul le fond est envoyé. Le texte est calculé comme dans
          l'admin (foncé sur pastel, aucun si pas de fond).
        - Couleur libre : le fond ET le texte sont envoyés.
        / POST — Swatch: background only, text computed like the admin.
        Free color: background and text are both posted.
        """
        from Administration.admin.products import couleur_de_texte_pour_un_fond_pastel

        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)

        serializer = PanneauArticleCouleurSerializer(data=request.POST)
        if not serializer.is_valid():
            context = self._contexte_apparence(
                product,
                erreur_feedback=_messages_d_erreur_du_serializer(serializer),
            )
            return render(
                request, "laboutik/partial/article_panel_apparence.html", context
            )

        nouvelle_couleur_de_fond = serializer.validated_data["couleur_fond_pos"]
        couleur_de_texte_envoyee = serializer.validated_data.get("couleur_texte_pos")

        if couleur_de_texte_envoyee:
            nouvelle_couleur_de_texte = couleur_de_texte_envoyee
        else:
            nouvelle_couleur_de_texte = couleur_de_texte_pour_un_fond_pastel(
                nouvelle_couleur_de_fond, product.couleur_texte_pos
            )

        product.couleur_fond_pos = nouvelle_couleur_de_fond or None
        product.couleur_texte_pos = nouvelle_couleur_de_texte or None
        product.save(update_fields=["couleur_fond_pos", "couleur_texte_pos"])

        context = self._contexte_apparence(
            product, message_feedback=_("Couleur enregistrée")
        )
        return self._repondre_avec_rechargement_de_la_grille(
            request, "laboutik/partial/article_panel_apparence.html", context
        )

    def apparence_icone(self, request, product_uuid):
        """
        POST — Change l'icône de la tuile. Vide = icône de la catégorie.
        / POST — Changes the tile icon. Empty = category icon.
        """
        self._verifier_mode_gerant(request)
        product = get_object_or_404(Product, uuid=product_uuid)

        serializer = PanneauArticleIconeSerializer(data=request.POST)
        if not serializer.is_valid():
            context = self._contexte_apparence(
                product, erreur_feedback=_messages_d_erreur_du_serializer(serializer)
            )
            return render(
                request, "laboutik/partial/article_panel_apparence.html", context
            )

        product.icon_pos = serializer.validated_data["icon_pos"] or None
        product.save(update_fields=["icon_pos"])

        context = self._contexte_apparence(
            product, message_feedback=_("Icône enregistrée")
        )
        return self._repondre_avec_rechargement_de_la_grille(
            request, "laboutik/partial/article_panel_apparence.html", context
        )


class BridgeThrottle(AnonRateThrottle):
    """
    Anti-brute-force sur le bridge : 10 requêtes/minute par IP.
    / Brute-force protection on bridge: 10 req/min per IP.
    """

    rate = "10/min"
    scope = "laboutik_auth_bridge"


@method_decorator(csrf_exempt, name="dispatch")
class LaBoutikAuthBridgeView(APIView):
    """
    Pont d'authentification hardware : échange une clé API contre un cookie session.
    / Hardware auth bridge: trades an API key for a session cookie.

    LOCALISATION : laboutik/views.py

    Flux :
    1. Client POST un formulaire avec : api_key
    2. Validation de la clé (401 si invalide)
    3. Si la clé n'a pas de user lié (legacy
     V1) : 400
    4. Si user.is_active=False (révoqué) : 401
    5. django.contrib.auth.login() pose le cookie sessionid
    6. set_expiry(12h) — session courte par hygiène

    CSRF exempt : légitime car
    - la clé API joue l'auth forte pour cette seule requête
    - le client Cordova/WebView n'a pas encore de cookie CSRF
    - les requêtes suivantes (avec cookie session) auront la protection CSRF normale

    Les bodies 401 sont intentionnellement vides : aucune info leak pour
    distinguer missing/invalid/revoked (side-channel évité). Seul le 400
    (legacy V1) renvoie un message explicite car cet état n'est pas
    sensible pour la sécurité (juste un flag de dette de code).
    / 401 bodies are intentionally empty: no info leak to distinguish
    missing/invalid/revoked (avoids side-channels). Only 400 (legacy V1)
    returns a descriptive message because that state is not security-
    sensitive (just a code-debt flag).

    COMMUNICATION :
    Reçoit : POST form-data avec champ 'api_key'=<key>
    Émet : 302 HttpResponseRedirect + Set-Cookie: sessionid=<key>
           - terminal_role KI (kiosque) → /kiosk/
           - autres rôles (LB, TI, ...) → /laboutik/caisse/
    Erreurs : 401 si clé absente/invalide/révoquée, 400 si clé V1, 429 si throttle
    """

    permission_classes = [AllowAny]
    throttle_classes = [BridgeThrottle]

    def post(self, request):
        # Extraction de la clé depuis le POST form-data
        # / Extract key from POST form-data
        api_key_string = request.POST.get("api_key", "").strip()

        # Pour l'injection conditionnelle de cordova.js afin de récupérer les plugin
        type_app = request.POST.get("type_app", "unknown").strip()

        if not api_key_string:
            # Log : tentative d'accès sans api_key dans le POST
            # / Log: access attempt without api_key in POST body
            logger.warning(
                "laboutik bridge: missing api_key in POST body from %s",
                request.META.get("REMOTE_ADDR"),
            )
            return HttpResponse(status=401)

        # Validation de la clé
        # / Key validation
        from BaseBillet.models import LaBoutikAPIKey

        try:
            api_key = LaBoutikAPIKey.objects.get_from_key(api_key_string)
        except LaBoutikAPIKey.DoesNotExist:
            # Log : clé API inconnue (possibly brute-force)
            # / Log: unknown API key (possibly brute-force)
            logger.warning(
                "laboutik bridge: unknown API key attempt from %s",
                request.META.get("REMOTE_ADDR"),
            )
            return HttpResponse(status=401)

        # Clé V1 sans user lié : non bridgeable
        # / V1 key without linked user: cannot be bridged
        if api_key.user is None:
            logger.info(
                "laboutik bridge: legacy V1 key used (name=%s), bridge refused",
                api_key.name,
            )
            return HttpResponse(
                _(
                    "Legacy API key, bridge flow not available. Please re-pair the device."
                ),
                status=400,
            )

        # User révoqué ?
        # / User revoked?
        term_user = api_key.user
        if not term_user.is_active:
            logger.warning(
                "laboutik bridge: revoked TermUser %s attempted bridge",
                term_user.email,
            )
            return HttpResponse(status=401)

        # Login Django natif : pose le cookie sessionid
        # / Native Django login: sets sessionid cookie
        login(request, term_user)

        # Session courte pour les terminaux (12h)
        # / Short session for terminals (12h)
        request.session.set_expiry(60 * 60 * 12)

        logger.info(
            "laboutik bridge: session opened for terminal %s",
            term_user.email,
        )
        # ajout du paramètres de requête type_app afin d'être récupérer par le front et le back après redirection
        # / append type_app query param so front and back can pick it up after redirect
        #
        # Routage selon le role du terminal : les bornes kiosk (KI) vont vers /kiosk/,
        # tous les autres roles (LB, TI...) gardent la caisse LaBoutik historique.
        # / Route by terminal role: kiosk terminals (KI) go to /kiosk/, all other
        # roles (LB, TI...) keep the historical LaBoutik POS.
        from AuthBillet.models import TibilletUser

        if term_user.terminal_role == TibilletUser.ROLE_KIOSQUE:
            return HttpResponseRedirect("/kiosk/?type_app=" + type_app)
        return HttpResponseRedirect("/laboutik/caisse?type_app=" + type_app)


def apparence_de_l_article(product):
    """
    La couleur de fond, la couleur du texte et l'icône que la tuile de l'article
    affiche vraiment : celles de l'article, sinon celles de sa catégorie.
    / The background, text color and icon the article's tile really shows.

    LOCALISATION : laboutik/views.py

    Même règle que _construire_donnees_articles() (tuiles de la caisse) et
    ArticlePanelViewSet.apparence_detail(). Sert aux mini-tuiles du mode édition :
    liste « Ajouter un article » et fiche du panneau article.
    / Same rule as the POS tiles. Used by edit-mode mini tiles.

    :param product: Product, avec categorie_pos chargée (select_related)
    :return: dict {couleur_fond, couleur_texte, icone}
    """
    categorie = product.categorie_pos
    couleur_fond_de_la_categorie = categorie.couleur_fond if categorie else None
    couleur_texte_de_la_categorie = categorie.couleur_texte if categorie else None
    icone_de_la_categorie = categorie.icon if categorie else None
    return {
        "couleur_fond": product.couleur_fond_pos or couleur_fond_de_la_categorie or "#17a2b8",
        "couleur_texte": product.couleur_texte_pos or couleur_texte_de_la_categorie or "#333333",
        "icone": product.icon_pos or icone_de_la_categorie or "",
    }



# Les relations lues par tva_et_compte_de_l_article() : à passer à select_related()
# pour ne pas faire une requête par article.
# / Relations read by tva_et_compte_de_l_article(), for select_related().
RELATIONS_POUR_LA_TVA_ET_LE_COMPTE = [
    "tva",
    "categorie_pos__compte_comptable",
    "consigne_remboursee__tva",
    "consigne_remboursee__categorie_pos__compte_comptable",
]


def tva_et_compte_de_l_article(product, comptes_du_plan_par_defaut, taux_du_lieu):
    """
    La TVA et le compte comptable qu'une vente de cet article prendra vraiment.
    / The VAT and the accounting code a sale of this article will really use.

    LOCALISATION : laboutik/views.py

    Aucune règle n'est réécrite ici : ce sont celles de la vente et de l'export
    comptable (laboutik/plan_comptable.py).
    - TVA : taux_de_tva_du_produit() : celle de l'article, sinon le taux par
      défaut du lieu (jamais celle de la catégorie) ; 0 pour une recharge ; celle
      du gobelet pour un retour de consigne.
    - Compte : compte_pour_produit() : en général celui de la catégorie de caisse.
    Sert au mode édition : pastille des tuiles (_ajouter_la_tva_et_le_compte_aux_tuiles)
    et fiche du panneau article.
    / Uses the sale and export rules as they are. For edit mode tiles and card.

    :param product: Product, chargé avec RELATIONS_POUR_LA_TVA_ET_LE_COMPTE
    :param comptes_du_plan_par_defaut: comptes_du_plan_par_defaut_du_lieu(), lu une fois
    :param taux_du_lieu: Configuration.vat_taxe, lu une fois
    :return: dict
        - taux_de_tva : Decimal, ou None si inconnu (retour de consigne sans gobelet)
        - tva_du_lieu : True si l'article n'a pas de TVA propre : le taux par défaut
          du lieu s'applique (à vérifier)
        - numero_de_compte, libelle_du_compte : "" si aucune règle ne donne de compte
          (l'export comptable le signalera)
    """
    try:
        taux_de_tva = taux_de_tva_du_produit(product, taux_du_lieu=taux_du_lieu)
    except ConsigneRembourseeManquante:
        taux_de_tva = None

    # Le produit qui porte la TVA : le gobelet pour un retour de consigne.
    # / The product carrying the VAT: the cup for a deposit return.
    produit_qui_porte_la_tva = product
    if product.methode_caisse == Product.RETOUR_CONSIGNE:
        produit_qui_porte_la_tva = product.consigne_remboursee
    est_une_recharge = product.methode_caisse in METHODES_CAISSE_DES_RECHARGES
    tva_du_lieu = (
        not est_une_recharge
        and produit_qui_porte_la_tva is not None
        and produit_qui_porte_la_tva.tva_id is None
    )

    try:
        compte = compte_pour_produit(
            product, comptes_du_plan_par_defaut=comptes_du_plan_par_defaut
        )
        numero_de_compte = compte.numero_de_compte
        libelle_du_compte = compte.libelle_du_compte
    except CompteComptableManquant:
        numero_de_compte = ""
        libelle_du_compte = ""

    return {
        "taux_de_tva": taux_de_tva,
        "tva_du_lieu": tva_du_lieu,
        "numero_de_compte": numero_de_compte,
        "libelle_du_compte": libelle_du_compte,
    }


def _ajouter_la_tva_et_le_compte_aux_tuiles(articles):
    """
    Mode gérant : ajoute à chaque tuile d'article la clé « compta »
    (tva_et_compte_de_l_article). La tuile l'affiche en mode édition
    (cotton/articles.html, .article-compta).
    / Manager mode: adds the "compta" key to each article tile.

    LOCALISATION : laboutik/views.py

    Trois requêtes en tout, quel que soit le nombre de tuiles : les produits avec
    leurs relations, les comptes du plan par défaut, la configuration du lieu.
    Les tuiles billet (PV Billetterie, clé « event ») sont écartées : leur id est
    « <uuid de l'évènement>__<uuid du tarif> », pas l'uuid d'un produit, et le
    filtre uuid__in le refuserait (ValidationError). Elles n'ont pas de clé « compta ».
    / Ticket tiles (key "event") are skipped: their id is not a product uuid.

    :param articles: la liste rendue par _construire_donnees_articles() (modifiée)
    """
    identifiants_des_tuiles = []
    for article in articles:
        la_tuile_est_un_billet = "event" in article
        if not la_tuile_est_un_billet:
            identifiants_des_tuiles.append(article["id"])
    produits_par_identifiant = {}
    for produit in Product.objects.filter(uuid__in=identifiants_des_tuiles).select_related(
        *RELATIONS_POUR_LA_TVA_ET_LE_COMPTE
    ):
        produits_par_identifiant[str(produit.uuid)] = produit

    comptes_du_plan_par_defaut = comptes_du_plan_par_defaut_du_lieu()
    taux_du_lieu = Configuration.get_solo().vat_taxe
    for article in articles:
        produit = produits_par_identifiant.get(article["id"])
        if produit is None:
            continue
        article["compta"] = tva_et_compte_de_l_article(
            produit, comptes_du_plan_par_defaut, taux_du_lieu
        )


class ModeEditionViewSet(viewsets.ViewSet):
    """
    Mode édition de la caisse : enregistre l'ordre des tuiles et des catégories.
    / POS edit mode: saves the order of tiles and categories.

    LOCALISATION : laboutik/views.py

    FLUX :
    1. Le gérant touche « Modifier » (cotton/header.html) : mode_edition.js passe
       la caisse en mode édition et active SortableJS.
    2. Il lâche une tuile ou une catégorie : mode_edition.js envoie la liste des
       uuid, dans le nouvel ordre, à l'une des deux actions ci-dessous.
    3. La vue valide la liste (serializer), puis redistribue les places
       (laboutik/ordre_affichage.py). Réponse vide (204).
    4. mode_edition.js recharge la grille et le menu, dans tous les cas.

    Une erreur est rendue en 400 avec laboutik/partial/hx_messages.html : le
    navigateur la place dans #messages (jamais dans le <body> entier).
    / Validates the uuid list, redistributes places, answers 204.
    / Errors: 400 with the message partial, swapped into #messages.
    """

    # Mêmes permissions que le panneau article (ArticlePanelViewSet).
    # / Same permissions as the article panel.
    permission_classes = [HasLaBoutikTerminalAccess, HasResponsableCaisseEnSession]

    def handle_exception(self, exc):
        # Caisse pas encore ouverte : retour à l'écran d'ouverture.
        # / Register not opened yet: back to the opening screen.
        reponse_caisse_fermee = _renvoyer_vers_l_ecran_d_ouverture_si_caisse_fermee(
            self, exc
        )
        if reponse_caisse_fermee is not None:
            return reponse_caisse_fermee
        return super().handle_exception(exc)

    def _verifier_mode_gerant(self, request):
        """
        Refuse la requête si le responsable n'est pas en mode gérant.
        Le mode gérant est LU EN BASE, jamais envoyé par le navigateur.
        / Refuses the request outside manager mode (read from the database).
        """
        if not _responsable_en_mode_gerant(request):
            raise PermissionDenied(_("Réservé au mode gérant."))

    def ordre_des_articles(self, request):
        """
        POST — Range les tuiles dans l'ordre reçu.
        / POST — Orders tiles in the received order.
        """
        self._verifier_mode_gerant(request)

        serializer = OrdreDesProduitsSerializer(data=request.POST)
        if not serializer.is_valid():
            reponse_d_erreur = _render_erreur_toast(
                request, _messages_d_erreur_du_serializer(serializer)
            )
            reponse_d_erreur.status_code = 400
            return reponse_d_erreur

        redistribuer_les_places_des_produits(serializer.validated_data["produits"])
        # Les autres caisses du lieu se rechargeront dès qu'elles seront libres
        # (chantier 05, wsocket/broadcast.py). / Other terminals reload when free.
        prevenir_les_caisses_que_les_articles_ont_change()
        return HttpResponse(status=204)

    def ordre_des_categories(self, request):
        """
        POST — Range les catégories du menu dans l'ordre reçu.
        / POST — Orders the menu categories in the received order.
        """
        self._verifier_mode_gerant(request)

        serializer = OrdreDesCategoriesSerializer(data=request.POST)
        if not serializer.is_valid():
            reponse_d_erreur = _render_erreur_toast(
                request, _messages_d_erreur_du_serializer(serializer)
            )
            reponse_d_erreur.status_code = 400
            return reponse_d_erreur

        redistribuer_les_places_des_categories(
            serializer.validated_data["categories"]
        )
        # Les autres caisses du lieu se rechargeront dès qu'elles seront libres
        # (chantier 05, wsocket/broadcast.py). / Other terminals reload when free.
        prevenir_les_caisses_que_les_articles_ont_change()
        return HttpResponse(status=204)

    # --- Ajouter un article au point de vente (vue « Tous ») --------------- #
    # --- Add an article to the point of sale ("All" view) ---------------- #

    NOMBRE_MAXIMUM_D_ARTICLES_PROPOSES = 30

    def _point_de_vente_du_responsable_ou_404(self, request, uuid_pv_recu):
        """
        Le point de vente de la caisse, s'il est visible, ouvrable par le
        responsable, et pas de type Billetterie (ses tuiles sont les billets des
        évènements). INDISPENSABLE : ce queryset VALIDE l'uuid reçu. Un gérant
        n'ajoute jamais un article à un point de vente qu'il ne peut pas ouvrir.
        / The register's POS: visible, openable by the manager, not ticketing.
        """
        try:
            uuid_du_point_de_vente = uuid_module.UUID(str(uuid_pv_recu))
        except ValueError:
            raise Http404()
        responsable = responsable_de_la_session(request)
        points_de_vente_autorises = responsable.points_de_vente.filter(
            hidden=False
        ).exclude(comportement=PointDeVente.BILLETTERIE)
        return get_object_or_404(points_de_vente_autorises, uuid=uuid_du_point_de_vente)

    def _contexte_ajout_article(
        self, point_de_vente, recherche="", message_feedback=None, erreur_feedback=None
    ):
        """
        Contexte de l'écran « Ajouter un article » : au plus 30 articles absents
        de ce point de vente, triés par nom, filtrés par la recherche. Pour chacun :
        sa mini-tuile (apparence_de_l_article), sa catégorie, sa TVA, et s'il a un
        tarif vendable en caisse (même règle que les tuiles).
        / Context of the "Add an article" screen.

        Gabarits : point_de_vente_ajout_article.html et ..._liste.html
        """
        articles_proposes = articles_ajoutables_au_point_de_vente(point_de_vente).annotate(
            a_un_tarif_vendable=Exists(
                _tarifs_vendables_a_la_caisse().filter(product=OuterRef("pk"))
            )
        )
        recherche_nettoyee = recherche.strip()
        if recherche_nettoyee:
            articles_proposes = articles_proposes.filter(
                name__icontains=recherche_nettoyee
            )
        articles_proposes = articles_proposes.order_by("name")[
            : self.NOMBRE_MAXIMUM_D_ARTICLES_PROPOSES
        ]

        lignes = []
        for produit in articles_proposes:
            lignes.append(
                {
                    "produit": produit,
                    "apparence": apparence_de_l_article(produit),
                    "a_un_tarif_vendable": produit.a_un_tarif_vendable,
                }
            )

        return {
            "point_de_vente": point_de_vente,
            "recherche": recherche_nettoyee,
            "lignes": lignes,
            "message_feedback": message_feedback,
            "erreur_feedback": erreur_feedback,
        }

    def ajout_article_formulaire(self, request):
        """
        GET — Écran « Ajouter un article à <point de vente> ».
        Avec liste_seulement=1 (recherche HTMX), seule la liste est rendue.
        / GET — "Add an article" screen; only the list for a search request.
        """
        self._verifier_mode_gerant(request)
        point_de_vente = self._point_de_vente_du_responsable_ou_404(
            request, request.GET.get("uuid_pv", "")
        )
        context = self._contexte_ajout_article(
            point_de_vente, recherche=request.GET.get("q", "")
        )
        if request.GET.get("liste_seulement"):
            return render(
                request, "laboutik/partial/point_de_vente_ajout_article_liste.html", context
            )
        return render(
            request, "laboutik/partial/point_de_vente_ajout_article.html", context
        )

    def ajout_article(self, request):
        """
        POST — Ajoute l'article à ce point de vente. Sa catégorie, sa TVA et son
        poids ne changent pas : il garde sa famille et sa place dans l'ordre global
        (le gérant le déplace ensuite au glisser-déposer).
        / POST — Adds the article to this POS. Category, VAT and weight unchanged.

        La ligne touchée se retire seule côté navigateur (hx-swap="delete"). La
        réponse ne porte que des morceaux hors bande : le message, et la liste si
        elle est désormais vide (point_de_vente_ajout_article_reponse.html).
        Un refus (article déjà dans ce point de vente, ou non ajoutable) répond
        aussi en 200 : la ligne disparaît, ce qui est juste, et l'erreur s'affiche.
        htmx n'appliquerait pas une réponse 4xx.
        / The row removes itself; the response only holds out-of-band parts.
        """
        self._verifier_mode_gerant(request)
        point_de_vente = self._point_de_vente_du_responsable_ou_404(
            request, request.POST.get("uuid_pv", "")
        )
        # La recherche en cours (envoyée par hx-include) : pour savoir si la liste
        # affichée est vide après l'ajout.
        # / The current search: to know whether the shown list is now empty.
        recherche_en_cours = request.POST.get("q", "")

        serializer = AjoutArticleAuPointDeVenteSerializer(
            data=request.POST, context={"point_de_vente": point_de_vente}
        )
        if not serializer.is_valid():
            context = self._contexte_ajout_article(
                point_de_vente,
                recherche=recherche_en_cours,
                erreur_feedback=_messages_d_erreur_du_serializer(serializer),
            )
            return render(
                request,
                "laboutik/partial/point_de_vente_ajout_article_reponse.html",
                context,
            )

        produit = serializer.validated_data["produit"]
        point_de_vente.products.add(produit)
        noter_dans_l_historique_de_l_admin(
            request,
            produit,
            _("ajouté au point de vente « %(nom)s »") % {"nom": point_de_vente.name},
        )

        message = _("« %(article)s » ajouté à %(point_de_vente)s.") % {
            "article": produit.name,
            "point_de_vente": point_de_vente.name,
        }
        l_article_a_un_tarif_vendable = (
            _tarifs_vendables_a_la_caisse().filter(product=produit).exists()
        )
        if not l_article_a_un_tarif_vendable:
            message = message + " " + _(
                "Il n'a pas de tarif vendable en caisse : il n'aura pas de tuile."
            )

        context = self._contexte_ajout_article(
            point_de_vente, recherche=recherche_en_cours, message_feedback=message
        )
        # Les autres caisses du lieu se rechargeront dès qu'elles seront libres
        # (chantier 05, wsocket/broadcast.py). / Other terminals reload when free.
        prevenir_les_caisses_que_les_articles_ont_change()
        response = render(
            request, "laboutik/partial/point_de_vente_ajout_article_reponse.html", context
        )
        response["HX-Trigger"] = "articleModifieDepuisLePanneau"
        return response


    # --- Couleur, icône et TVA d'une catégorie (crayon du menu de gauche) ------ #
    # --- Category color, icon and VAT (left menu pencil) ----------------------- #

    def _contexte_categorie(
        self, categorie, valeurs_saisies, message_feedback=None, erreur_feedback=None
    ):
        """
        Contexte de l'écran « Catégorie <nom> » : valeurs saisies, palette pastel,
        icônes de l'admin, taux de TVA du lieu, nombre d'articles de la catégorie.
        / Context of the category screen.

        Gabarit : laboutik/templates/laboutik/partial/categorie_panel.html

        couleur_hors_palette : la couleur actuelle de la catégorie quand elle n'est
        pas dans la palette (choisie dans l'admin, ou par les fixtures). Le gabarit
        la propose cochée : sans elle, enregistrer effacerait la couleur.
        / Current out-of-palette color, offered checked so saving keeps it.
        """
        # Import local : Administration importe laboutik.views (import circulaire).
        # / Local import: circular import.
        from Administration.admin.products import (
            ICON_POS,
            PALETTE_PASTEL_CAISSE,
            codes_de_la_palette_pastel_caisse,
        )

        couleur_hors_palette = ""
        couleur_actuelle = categorie.couleur_fond or ""
        if couleur_actuelle:
            la_couleur_est_dans_la_palette = (
                couleur_actuelle.lower() in codes_de_la_palette_pastel_caisse()
            )
            if not la_couleur_est_dans_la_palette:
                couleur_hors_palette = couleur_actuelle

        return {
            "categorie": categorie,
            "valeurs_saisies": valeurs_saisies,
            "couleur_hors_palette": couleur_hors_palette,
            "groupes_de_couleurs": PALETTE_PASTEL_CAISSE,
            "icones": ICON_POS,
            "taux_de_tva": Tva.objects.order_by("tva_rate"),
            # Les articles de vente de la catégorie : ceux que « Appliquer ce taux »
            # touchera. / The category's sale articles, those "apply" will change.
            "nombre_d_articles_de_la_categorie": Product.objects.filter(
                categorie_pos=categorie
            )
            .filter(filtre_des_articles_modifiables_depuis_la_caisse())
            .count(),
            "message_feedback": message_feedback,
            "erreur_feedback": erreur_feedback,
        }

    def _valeurs_actuelles_de_la_categorie(self, categorie):
        """Les valeurs enregistrées, pour pré-remplir l'écran.
        / Saved values, to pre-fill the screen."""
        return {
            "couleur_fond": categorie.couleur_fond or "",
            "icon": categorie.icon or "",
            "tva_uuid": str(categorie.tva_id) if categorie.tva_id else "",
        }

    def categorie_formulaire(self, request, categorie_uuid):
        """
        GET — Écran « Catégorie <nom> » : couleur, icône, TVA.
        Ouvert par le crayon de la catégorie active (cotton/categories.html).
        INDISPENSABLE : le queryset de categories_proposees_dans_le_panneau()
        VALIDE l'uuid (la catégorie du financement participatif → 404).
        / GET — Category screen, opened by the menu pencil.
        """
        self._verifier_mode_gerant(request)
        categorie = get_object_or_404(
            categories_proposees_dans_le_panneau(), uuid=categorie_uuid
        )
        context = self._contexte_categorie(
            categorie, self._valeurs_actuelles_de_la_categorie(categorie)
        )
        return render(request, "laboutik/partial/categorie_panel.html", context)

    def categorie_modifier(self, request, categorie_uuid):
        """
        POST — Enregistre la couleur, l'icône et la TVA de la catégorie.
        Case « appliquer » cochée : tous les articles de la catégorie prennent ce
        taux, comme le bouton « Synchroniser la TVA » de l'admin. Les ventes
        passées gardent leur TVA (chaque ligne de vente la stocke).
        Réponse : l'écran avec un message, et HX-Trigger
        « articleModifieDepuisLePanneau » (articles.js recharge la grille et le
        menu : le liseré et les tuiles sans couleur propre suivent).
        / POST — Saves color, icon and VAT; optionally applies the VAT to articles.
        """
        from Administration.admin.products import couleur_de_texte_pour_un_fond_pastel

        self._verifier_mode_gerant(request)
        categorie = get_object_or_404(
            categories_proposees_dans_le_panneau(), uuid=categorie_uuid
        )

        serializer = CategorieModifierSerializer(
            data=request.POST, context={"categorie": categorie}
        )
        if not serializer.is_valid():
            context = self._contexte_categorie(
                categorie,
                valeurs_saisies=serializer.data,
                erreur_feedback=_messages_d_erreur_du_serializer(serializer),
            )
            return render(request, "laboutik/partial/categorie_panel.html", context)

        couleur_de_fond = serializer.validated_data["couleur_fond"]
        # Pour l'historique : les valeurs AVANT l'enregistrement.
        # / For the history: values BEFORE saving.
        ancienne_couleur = categorie.couleur_fond or _("aucune")
        ancienne_icone = categorie.icon or _("aucune")
        ancienne_tva_lisible = (
            floatformat(categorie.tva.tva_rate, "-2") if categorie.tva else _("aucune")
        )
        with db_transaction.atomic():
            categorie.couleur_fond = couleur_de_fond or None
            categorie.couleur_texte = couleur_de_texte_pour_un_fond_pastel(
                couleur_de_fond, categorie.couleur_texte
            )
            categorie.icon = serializer.validated_data["icon"] or None
            categorie.tva = serializer.validated_data["tva"]
            categorie.save(
                update_fields=["couleur_fond", "couleur_texte", "icon", "tva"]
            )

            # Une ligne d'historique pour la catégorie, avec ce qui a changé.
            # / One history line for the category, with what changed.
            nouvelle_couleur = categorie.couleur_fond or _("aucune")
            nouvelle_icone = categorie.icon or _("aucune")
            nouvelle_tva_lisible = (
                floatformat(categorie.tva.tva_rate, "-2") if categorie.tva else _("aucune")
            )
            changements = []
            if nouvelle_couleur != ancienne_couleur:
                changements.append(
                    _("couleur : %(avant)s → %(apres)s")
                    % {"avant": ancienne_couleur, "apres": nouvelle_couleur}
                )
            if nouvelle_icone != ancienne_icone:
                changements.append(
                    _("icône : %(avant)s → %(apres)s")
                    % {"avant": ancienne_icone, "apres": nouvelle_icone}
                )
            if nouvelle_tva_lisible != ancienne_tva_lisible:
                changements.append(
                    _("TVA : %(avant)s → %(apres)s %%")
                    % {"avant": ancienne_tva_lisible, "apres": nouvelle_tva_lisible}
                )
            if changements:
                noter_dans_l_historique_de_l_admin(
                    request, categorie, " ; ".join(changements)
                )

            message = _("Catégorie « %(nom)s » enregistrée.") % {"nom": categorie.name}
            if serializer.validated_data["appliquer_la_tva_aux_articles"]:
                # Les articles de vente seulement : la TVA d'une adhésion ou d'un
                # billet se règle dans l'administration.
                # / Sale articles only.
                articles_a_mettre_a_jour = (
                    Product.objects.filter(categorie_pos=categorie)
                    .filter(filtre_des_articles_modifiables_depuis_la_caisse())
                    .select_related("tva")
                )
                # Historique de chaque article dont la TVA change vraiment.
                # / History of each article whose VAT really changes.
                for article in articles_a_mettre_a_jour:
                    if article.tva_id == categorie.tva_id:
                        continue
                    ancienne_tva_lisible = (
                        floatformat(article.tva.tva_rate, "-2")
                        if article.tva
                        else _("aucune")
                    )
                    noter_dans_l_historique_de_l_admin(
                        request,
                        article,
                        _(
                            "TVA : %(avant)s → %(apres)s %% (appliquée depuis la "
                            "catégorie « %(categorie)s »)"
                        )
                        % {
                            "avant": ancienne_tva_lisible,
                            "apres": floatformat(categorie.tva.tva_rate, "-2"),
                            "categorie": categorie.name,
                        },
                    )
                nombre_d_articles_mis_a_jour = articles_a_mettre_a_jour.update(
                    tva=categorie.tva
                )
                message = message + " " + _(
                    "TVA de %(taux)s %% appliquée à %(nombre)s articles."
                ) % {
                    "taux": floatformat(categorie.tva.tva_rate, "-2"),
                    "nombre": nombre_d_articles_mis_a_jour,
                }

        context = self._contexte_categorie(
            categorie,
            self._valeurs_actuelles_de_la_categorie(categorie),
            message_feedback=message,
        )
        response = render(request, "laboutik/partial/categorie_panel.html", context)
        # Les autres caisses du lieu se rechargeront dès qu'elles seront libres
        # (chantier 05, wsocket/broadcast.py). / Other terminals reload when free.
        prevenir_les_caisses_que_les_articles_ont_change()
        response["HX-Trigger"] = "articleModifieDepuisLePanneau"
        return response
