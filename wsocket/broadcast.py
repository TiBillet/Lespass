"""
Helper pour envoyer du HTML aux caisses connectees via WebSocket
/ Helper to send HTML to connected POS terminals via WebSocket

LOCALISATION : wsocket/broadcast.py

Fonctions principales :
1. broadcast_html() — generique, envoie un template rendu a un group
2. broadcast_jauge_event() — specifique, recalcule et broadcast la jauge d'un event
3. broadcast_stock_update() / broadcast_etat_stock() — badges de stock
4. prevenir_les_caisses_que_les_articles_ont_change() — « rechargez-vous des que
   vous etes libres » (mode edition de la caisse)

Le message_type correspond a la methode du consumer qui recevra le message.
Par exemple "jauge_update" appelle LaboutikConsumer.jauge_update().
Le point "." dans le type est converti en "_" par Channels.
"""

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def broadcast_html(group_name, template_name, context, message_type="notification"):
    """
    Rend un template HTML et l'envoie a toutes les caisses du group.
    / Renders an HTML template and sends it to all POS terminals in the group.

    :param group_name: Nom du group Redis (ex: "laboutik-pv-{uuid}")
    :param template_name: Chemin du template Django
    :param context: Dictionnaire de contexte pour le template
    :param message_type: Type de message (correspond a la methode du consumer)
    """
    # Rendre le template en HTML cote serveur
    # / Render the template to HTML server-side
    html_rendu = render_to_string(template_name, context)

    # Envoyer au group Redis (toutes les caisses connectees)
    # / Send to Redis group (all connected POS terminals)
    channel_layer = get_channel_layer()
    async_to_sync(channel_layer.group_send)(
        group_name,
        {
            "type": message_type,
            "html": html_rendu,
        },
    )


def broadcast_jauge_event(event):
    """
    Recalcule et broadcast la jauge d'un event a toutes les caisses du tenant.
    / Recalculates and broadcasts an event's gauge to all POS terminals in the tenant.

    LOCALISATION : wsocket/broadcast.py

    Appele via transaction.on_commit() depuis le signal post_save Ticket.
    Envoie a toutes les caisses du tenant (group laboutik-jauges-{schema}).
    Les PV qui n'affichent pas cet event ignorent le OOB swap (pas d'ID cible).

    Chaque tuile billet a sa propre jauge :
    - Si Price.stock est defini → jauge par tarif (tickets vendus pour cette Price)
    - Sinon → jauge globale de l'event (Event.jauge_max)

    FLUX :
    1. Recalcule la jauge globale de l'event (pour la sidebar)
    2. Pour chaque Price publiee EUR de l'event, recalcule la jauge par tuile
    3. Rend le template hx_jauge_billet.html (N blocs OOB tuiles + 1 sidebar)
    4. Envoie via broadcast_html() au group tenant-scoped

    :param event: Instance Event (rechargee depuis la DB)
    """
    from django.db import connection
    from BaseBillet.models import Price, Ticket

    # --- Jauge globale de l'event (pour la sidebar) ---
    # / Global event gauge (for the sidebar)
    places_vendues_event = event.valid_tickets_count()
    jauge_max_event = event.jauge_max or 0
    pourcentage_event = (
        int(round(places_vendues_event / jauge_max_event * 100))
        if jauge_max_event
        else 0
    )
    est_complet_event = event.complet()

    event_data = {
        "uuid": str(event.uuid),
        "jauge_max": jauge_max_event,
        "places_vendues": places_vendues_event,
        "pourcentage": pourcentage_event,
        "complet": est_complet_event,
    }

    # --- Jauge par tuile (1 tuile = 1 Price) ---
    # Reproduit la logique de _construire_donnees_articles() lignes 393-418
    # / Per-tile gauge (1 tile = 1 Price)
    # Replicates the logic from _construire_donnees_articles() lines 393-418
    # Event.products est un M2M vers Product
    # On cherche les Prices EUR publiees de ces Products
    # / Event.products is a M2M to Product
    # We look for published EUR Prices of those Products
    produits_de_levent = event.products.all()
    prix_euros = Price.objects.filter(
        product__in=produits_de_levent,
        publish=True,
        asset__isnull=True,
    ).select_related("product")

    tuiles = []
    for price in prix_euros:
        if price.stock is not None and price.stock > 0:
            # Jauge par tarif — compter les tickets vendus pour cette Price
            # / Per-rate gauge — count tickets sold for this Price
            places_vendues_tuile = Ticket.objects.filter(
                reservation__event__pk=event.pk,
                pricesold__price__pk=price.pk,
                status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED],
            ).count()
            jauge_max_tuile = price.stock
            est_complet_tuile = places_vendues_tuile >= price.stock
        else:
            # Jauge globale de l'event
            # / Global event gauge
            places_vendues_tuile = places_vendues_event
            jauge_max_tuile = jauge_max_event
            est_complet_tuile = est_complet_event

        pourcentage_tuile = (
            int(round(places_vendues_tuile / jauge_max_tuile * 100))
            if jauge_max_tuile
            else 0
        )

        tuiles.append(
            {
                # ID composite event__price — meme format que article.id dans la tuile
                # / Composite event__price ID — same format as article.id in the tile
                "id": f"{event.uuid}__{price.uuid}",
                "jauge_max": jauge_max_tuile,
                "places_vendues": places_vendues_tuile,
                "pourcentage": pourcentage_tuile,
                "complet": est_complet_tuile,
            }
        )

    # Group tenant-scoped : toutes les caisses du tenant recoivent le broadcast
    # / Tenant-scoped group: all POS terminals in the tenant receive the broadcast
    group_name = f"laboutik-jauges-{connection.schema_name}"

    logger.info(
        f"[WS] Broadcast jauge event {event.name} "
        f"({places_vendues_event}/{jauge_max_event}, {len(tuiles)} tuiles) "
        f"→ {group_name}"
    )

    broadcast_html(
        group_name=group_name,
        template_name="laboutik/partial/hx_jauge_billet.html",
        context={"event": event_data, "tuiles": tuiles},
        message_type="jauge_update",
    )


def broadcast_stock_update(produits_stock_data):
    """
    Broadcast la mise à jour des badges stock à toutes les caisses du tenant.
    / Broadcasts stock badge updates to all POS terminals in the tenant.

    LOCALISATION : wsocket/broadcast.py

    Appelé via transaction.on_commit() depuis _creer_lignes_articles()
    après chaque décrémentation de stock.

    Le group laboutik-jauges-{schema} est déjà rejoint par tous les consumers
    (voir LaboutikConsumer.connect()).

    :param produits_stock_data: liste de dicts avec les données stock mises à jour.
        Chaque dict : {product_uuid, quantite, unite, en_alerte, en_rupture, bloquant, quantite_lisible}
    """
    from django.db import connection

    if not produits_stock_data:
        return

    group_name = f"laboutik-jauges-{connection.schema_name}"

    logger.info(
        f"[WS] Broadcast stock update : {len(produits_stock_data)} produit(s) "
        f"→ {group_name}"
    )

    broadcast_html(
        group_name=group_name,
        template_name="laboutik/partial/hx_stock_badge.html",
        context={"produits_stock": produits_stock_data},
        message_type="stock_update",
    )


def donnees_badge_stock(stock):
    """
    Construit les données du badge stock d'une tuile, pour hx_stock_badge.html.
    / Builds the tile stock badge data, for hx_stock_badge.html.

    LOCALISATION : wsocket/broadcast.py

    Une seule fonction pour toutes les mises à jour (ventes, admin, panel, tireuses) :
    le badge a toujours les mêmes informations, quel que soit le chemin.
    Le stock doit être à jour (refresh_from_db) AVANT l'appel.
    / One function for every update path, so the badge always carries the same data.
    The stock must be fresh (refresh_from_db) BEFORE calling.

    Le JS de la caisse lit sur le badge (articles.js, tarif.js) :
    - data-stock-quantite : quantité disponible ;
    - data-autoriser-hors-stock : "false" si la vente hors stock est interdite ;
    - data-stock-bloquant : rupture ET vente hors stock interdite.
    afficher_en_caisse ne pilote que la pastille visible : les data-* restent
    rendus, pour que la garde JS bloque comme le serveur.
    / afficher_en_caisse only drives the visible badge; data-* are always rendered.
    suivi (Stock.actif) faux : badge vide, SANS data-* : la tuile se comporte
    comme un produit sans stock (pas de garde, pas de blocage).
    / suivi false: empty badge without data-*, like a product without stock.

    :param stock: instance inventaire.models.Stock
    :return: dict {product_uuid, quantite, unite, en_alerte, en_rupture, bloquant,
             autoriser_vente_hors_stock, afficher_en_caisse, suivi, quantite_lisible}
    """
    # Import local : laboutik.views importe ce module (évite l'import circulaire)
    # / Local import: laboutik.views imports this module (avoids circular import)
    from laboutik.validation_des_lignes import etat_du_stock_a_la_caisse
    from laboutik.views import _formater_stock_lisible

    # La caisse montre le stock DISPONIBLE : le stock réel moins ce que les ventes
    # en attente (additions de table, ventes en pause) réservent.
    # / The register shows AVAILABLE stock: real stock minus what pending sales reserve.
    etat_a_la_caisse = etat_du_stock_a_la_caisse(stock)

    return {
        "product_uuid": str(stock.product_id),
        "quantite": etat_a_la_caisse["quantite"],
        "unite": stock.unite,
        "en_alerte": etat_a_la_caisse["en_alerte"],
        "en_rupture": etat_a_la_caisse["en_rupture"],
        "bloquant": etat_a_la_caisse["bloquant"],
        "autoriser_vente_hors_stock": stock.autoriser_vente_hors_stock,
        "afficher_en_caisse": stock.afficher_en_caisse,
        "suivi": stock.actif,
        "quantite_lisible": _formater_stock_lisible(
            etat_a_la_caisse["quantite"], stock.unite
        ),
    }


def broadcast_etat_stock(stock):
    """
    Envoie l'état à jour d'UN stock à toutes les caisses du lieu.
    / Sends the up-to-date state of ONE stock to all POS terminals of the venue.

    LOCALISATION : wsocket/broadcast.py

    Utilisée pour les changements de stock faits HORS vente :
    réception, perte, offert, ajustement, débit mètre (via StockService),
    et modification de la fiche stock dans l'admin (StockAdmin.save_model).
    Les ventes, elles, passent par _creer_lignes_articles (laboutik/views.py).

    FLUX :
    1. Relit le stock en base (la quantité a été modifiée par un update() F()).
    2. Construit le dict attendu par hx_stock_badge.html (donnees_badge_stock).
    3. Appelle broadcast_stock_update() → OOB swap de #stock-badge-<uuid>.

    A appeler dans transaction.on_commit() : on ne prévient les caisses
    qu'une fois le changement enregistré pour de bon.

    Une erreur ici (Redis absent, par exemple) est journalisée mais ne remonte pas :
    le stock est déjà enregistré, l'admin ne doit pas afficher une erreur 500.
    / Errors are logged, not raised: the stock change is already committed.

    :param stock: instance inventaire.models.Stock
    """
    try:
        stock.refresh_from_db()
        donnees_du_badge = donnees_badge_stock(stock)
        broadcast_stock_update([donnees_du_badge])
    except Exception as erreur:
        logger.exception(f"[WS] Broadcast etat stock impossible : {erreur}")


def prevenir_les_caisses_que_les_articles_ont_change():
    """
    Prévient toutes les caisses du lieu que les articles ont changé (ordre,
    catégories, tarifs, apparence...) : chacune se rechargera dès qu'elle sera
    libre (panier vide, rien d'ouvert).
    / Tells every POS terminal of the venue that the articles changed: each one
    reloads once it is free (empty cart, nothing open).

    LOCALISATION : wsocket/broadcast.py
    SPEC : TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/CHANTIER-05-rechargement-par-websocket.md

    Appelée par le mode édition de la caisse (laboutik/views.py), après chaque
    modification réussie : ArticlePanelViewSet._repondre_avec_rechargement_de_la_grille()
    et ModeEditionViewSet (ordre des articles et des catégories, ajout au point
    de vente, création d'un article, crayon de la catégorie).

    FLUX :
    1. Le groupe est celui des jauges du lieu (laboutik-jauges-<schéma>), déjà
       rejoint par toutes les caisses (LaboutikConsumer.connect). Le schéma vient
       de la requête : le message ne sort jamais du lieu.
    2. L'envoi attend la fin de la transaction (on_commit) : rien ne part si
       elle est annulée. Hors transaction, il part tout de suite.
    3. Le message est le marqueur hx_articles_modifies.html, remplacé hors bande
       chez chaque caisse. Il ne porte aucune donnée.
    4. articles.js lit le marqueur (data-en-attente="true") et recharge la
       grille au moment libre.

    Une erreur à l'envoi (Redis absent, par exemple) est journalisée mais ne
    remonte pas : la modification est déjà enregistrée, le gérant ne doit pas
    voir une erreur 500. Même règle que broadcast_etat_stock().
    / Errors are logged, not raised: the change is already committed.
    """
    from django.db import connection, transaction

    nom_du_groupe_du_lieu = f"laboutik-jauges-{connection.schema_name}"

    def envoyer_le_message():
        try:
            broadcast_html(
                nom_du_groupe_du_lieu,
                "laboutik/partial/hx_articles_modifies.html",
                {},
                message_type="articles_modifies",
            )
        except Exception as erreur:
            logger.exception(
                f"[WS] Message « articles modifiés » impossible : {erreur}"
            )

    transaction.on_commit(envoyer_le_message)
