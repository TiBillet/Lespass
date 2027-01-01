"""
Backend d'impression Sunmi Inner (WebSocket vers la tablette Sunmi).
Envoie des commandes JSON au PrinterConsumer via le channel layer Redis.
L'app Android sur la tablette Sunmi interprete les commandes et imprime.
/ Sunmi Inner printing backend (WebSocket to Sunmi tablet).
Sends JSON commands to PrinterConsumer via the Redis channel layer.
The Android app on the Sunmi tablet interprets commands and prints.

LOCALISATION : laboutik/printing/sunmi_inner.py

FLUX :
1. can_print() verifie que l'imprimante est active
2. print_ticket() convertit le ticket_data en liste de commandes JSON
3. Envoie les commandes au group Redis `printer-{printer.uuid}`
4. Le PrinterConsumer (wsocket/consumers.py) recoit et transmet au navigateur/app

DEPENDENCIES :
- Django Channels (channel layer Redis)
- PrinterConsumer dans wsocket/consumers.py
"""
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import connection
from django.utils import timezone

from laboutik.printing.base import PrinterBackend, nom_du_groupe_websocket

logger = logging.getLogger(__name__)


def ticket_data_to_json_commands(ticket_data):
    """
    Convertit un dict ticket_data en liste de commandes JSON
    pour l'app Sunmi Inner.
    / Converts a ticket_data dict to a list of JSON commands
    for the Sunmi Inner app.

    LOCALISATION : laboutik/printing/sunmi_inner.py

    Le meme ticket part aussi en ESC/POS (laboutik/printing/escpos_builder.py) pour
    les imprimantes reseau, cloud et mock. Les deux traductions doivent imprimer les
    memes lignes, dans le meme ordre : un bloc ajoute d'un cote doit l'etre de
    l'autre. Test de parite : tests/pytest/test_ticket_client_imprime.py
    (test_la_sunmi_interne_imprime_les_memes_lignes_que_l_imprimante_escpos).
    / The same receipt is also built as ESC/POS: both must print the same lines,
    in the same order. A parity test enforces it.

    :param ticket_data: dict avec header, legal, articles, total, cascade_detail,
                        tva_breakdown, total_ht, total_tva, qrcode, footer,
                        is_duplicata, is_simulation, unite
    :return: list de dicts (commandes JSON)
    """
    commands = []

    # Unite des montants : "EUR" (defaut), ou le nom de la monnaie d'un ticket en
    # points ou en temps. « EUR » reste colle au nombre (« 5.00EUR ») ; un nom de
    # monnaie en est separe (« 300.00 Points fidélité »).
    # / Amount unit: "EUR" (default) or a points/time currency name.
    unite_du_ticket = ticket_data.get("unite", "EUR")
    suffixe_de_l_unite = unite_du_ticket if unite_du_ticket == "EUR" else f" {unite_du_ticket}"

    # --- En-tete ---
    # / Header
    header = ticket_data.get("header", {})
    title = header.get("title", "")
    subtitle = header.get("subtitle", "")
    date_text = header.get("date", "")

    if title:
        commands.append({
            "type": "text",
            "value": title,
            "bold": True,
            "size": 2,
            "align": "center",
        })
    # Le numero du justificatif (ticket de vente : « Vente n° 12 »). Meme regle que
    # escpos_builder.
    # / The receipt number. Same rule as escpos_builder.
    numero_du_justificatif = header.get("numero", "")
    if numero_du_justificatif:
        commands.append({
            "type": "text",
            "value": numero_du_justificatif,
            "bold": True,
            "align": "center",
        })
    # Le commentaire de la commande, en gros. Meme regle que escpos_builder.
    # / The order's comment, in large type. Same rule as escpos_builder.
    commentaire = header.get("commentaire", "")
    if commentaire:
        commands.append({
            "type": "text",
            "value": commentaire,
            "bold": True,
            "size": 2,
            "align": "center",
        })
    # Le numero de la vente, sous le numero de commande (bon de preparation). Meme
    # regle que escpos_builder.
    # / The sale number, under the order number. Same rule as escpos_builder.
    numero_de_vente = header.get("numero_de_vente", "")
    if numero_de_vente:
        commands.append({
            "type": "text",
            "value": numero_de_vente,
            "align": "center",
        })
    if subtitle:
        commands.append({
            "type": "text",
            "value": subtitle,
            "align": "center",
        })
    if date_text:
        commands.append({
            "type": "text",
            "value": date_text,
            "align": "center",
        })

    # --- Mentions legales (raison sociale, adresse, SIRET, TVA) ---
    # Obligatoires sur un ticket de vente (LNE exigence 3). Meme regle que
    # escpos_builder.
    # / Legal mentions (mandatory, LNE req. 3). Same rule as escpos_builder.
    legal = ticket_data.get("legal")
    if legal:
        business_name = legal.get("business_name", "")
        if business_name:
            commands.append({
                "type": "text",
                "value": business_name,
                "bold": True,
                "align": "center",
            })
        address = legal.get("address", "")
        if address:
            commands.append({
                "type": "text",
                "value": address,
                "align": "center",
            })
        siret = legal.get("siret", "")
        if siret:
            commands.append({
                "type": "text",
                "value": f"SIRET: {siret}",
                "align": "center",
            })
        tva_number = legal.get("tva_number", "")
        if tva_number:
            commands.append({
                "type": "text",
                "value": f"TVA: {tva_number}",
                "align": "center",
            })

    if title or subtitle or date_text or legal:
        commands.append({
            "type": "text",
            "value": "--------------------------------",
            "align": "left",
        })

    # --- Mention DUPLICATA (en haut, bien visible), puis la date de cette
    # impression. Meme regle que escpos_builder.
    # / DUPLICATE mention, then this print's date. Same rule as escpos_builder.
    if ticket_data.get("is_duplicata", False):
        commands.append({
            "type": "text",
            "value": "*** DUPLICATA ***",
            "bold": True,
            "size": 2,
            "align": "center",
        })
        date_d_impression = header.get("date_d_impression", "")
        if date_d_impression:
            commands.append({
                "type": "text",
                "value": f"Imprimé le {date_d_impression}",
                "align": "center",
            })
        commands.append({
            "type": "text",
            "value": "--------------------------------",
            "align": "left",
        })

    # --- Mention SIMULATION (mode ecole, LNE exigence 5). Meme regle que
    # escpos_builder.
    # / SIMULATION label (training mode, LNE req. 5). Same rule as escpos_builder.
    if ticket_data.get("is_simulation", False):
        commands.append({
            "type": "text",
            "value": "*** SIMULATION ***",
            "bold": True,
            "size": 2,
            "align": "center",
        })

    # --- Articles ---
    # / Articles
    articles = ticket_data.get("articles", [])
    for article in articles:
        article_name = article.get("name", "")

        # Ligne de texte seul (titre de partie, ligne sans argent d'un reçu) : le nom
        # seul, sans quantité ni prix. Même règle que escpos_builder.
        # / Text-only line: the name only. Same rule as escpos_builder.
        if article.get("texte_seul"):
            commands.append({
                "type": "text",
                "value": article_name,
                "align": "left",
            })
            continue

        article_qty = article.get("qty", 1)
        article_price = article.get("price", 0)
        article_total = article.get("total", 0)
        weight_detail = article.get("weight_detail")

        # Meme logique que escpos_builder : un prix non nul (negatif compris) =
        # format vente, sinon cuisine. Une vente au poids ou au volume n'imprime pas
        # sa quantite sur la ligne : le detail du poids la porte, en dessous.
        # / Same logic as escpos_builder: a non-zero price (negative included) =
        #   sale format, otherwise kitchen. A weight sale prints its weight detail below.
        article_a_un_prix = article_price is not None and article_price != 0

        if article_a_un_prix:
            total_euros = f"{article_total / 100:.2f}"
            if weight_detail:
                line = f"{article_name}  {total_euros}{suffixe_de_l_unite}"
            else:
                line = f"{article_name} x{article_qty}  {total_euros}{suffixe_de_l_unite}"
        else:
            line = f"{article_qty} x {article_name}"

        commands.append({
            "type": "text",
            "value": line,
            "align": "left",
        })

        # Vente au poids ou au volume : le detail du poids et du prix au kg / litre,
        # sous l'article (« 0,350 kg x 12,90 €/kg »). Meme regle que escpos_builder.
        # / Weight / volume sale: the weight and price per kg / litre, under the item.
        if weight_detail:
            commands.append({
                "type": "text",
                "value": weight_detail,
                "align": "left",
            })

        # La part offerte d'un article, sous l'article. Meme regle que escpos_builder.
        # / An item's offered part, under the item. Same rule as escpos_builder.
        detail_offert = article.get("detail_offert")
        if detail_offert:
            commands.append({
                "type": "text",
                "value": detail_offert,
                "align": "left",
            })

    if articles:
        commands.append({
            "type": "text",
            "value": "--------------------------------",
            "align": "left",
        })

    # --- Total ---
    # / Total
    total_data = ticket_data.get("total", {})
    total_amount = total_data.get("amount", 0)
    total_label = total_data.get("label", "")

    # Le TOTAL est imprime meme a 0 (articles offerts, retour de consigne), comme
    # escpos_builder.
    # / TOTAL printed even at 0, like escpos_builder.
    total_est_present = "amount" in total_data and total_amount is not None
    if total_est_present:
        total_euros = f"{total_amount / 100:.2f}"
        commands.append({
            "type": "text",
            "value": f"TOTAL: {total_euros} {unite_du_ticket}",
            "bold": True,
            "align": "left",
        })

    if total_label:
        commands.append({
            "type": "text",
            "value": total_label,
            "align": "left",
        })

    # --- Detail des moyens de paiement ---
    # Meme regle que escpos_builder : seulement si au moins deux moyens ont servi.
    # / Same rule as escpos_builder: only when two methods or more were used.
    cascade_detail = ticket_data.get("cascade_detail", [])
    if len(cascade_detail) >= 2:
        for moyen in cascade_detail:
            montant_euros = f"{moyen.get('total', 0) / 100:.2f}"
            commands.append({
                "type": "text",
                "value": f"{moyen.get('name', '')}  {montant_euros}{suffixe_de_l_unite}",
                "align": "left",
            })

    # --- Ventilation TVA par taux, puis totaux HT et TVA ---
    # Obligatoire sur un ticket de vente (LNE exigence 3). Meme regle et meme
    # mise en colonnes que escpos_builder : la ligne tient en 32 caracteres.
    # / VAT breakdown by rate, then HT and VAT totals (LNE req. 3). Same rule and
    #   same columns as escpos_builder: a line fits in 32 characters.
    tva_breakdown = ticket_data.get("tva_breakdown", [])
    if tva_breakdown:
        commands.append({
            "type": "text",
            "value": "--------------------------------",
            "align": "left",
        })
        commands.append({
            "type": "text",
            "value": "TVA%     HT       TVA      TTC",
            "align": "left",
        })
        for tva_ligne in tva_breakdown:
            taux = tva_ligne.get("rate", "0.00")
            ht_euros = f"{tva_ligne.get('ht', 0) / 100:.2f}"
            tva_euros = f"{tva_ligne.get('tva', 0) / 100:.2f}"
            ttc_euros = f"{tva_ligne.get('ttc', 0) / 100:.2f}"
            commands.append({
                "type": "text",
                "value": f"{taux:>5}% {ht_euros:>7} {tva_euros:>7} {ttc_euros:>7}",
                "align": "left",
            })

        total_ht = ticket_data.get("total_ht", 0)
        total_tva = ticket_data.get("total_tva", 0)
        if total_ht or total_tva:
            commands.append({
                "type": "text",
                "value": "--------------------------------",
                "align": "left",
            })
            commands.append({
                "type": "text",
                "value": f"Total HT:  {total_ht / 100:.2f} EUR",
                "align": "left",
            })
            commands.append({
                "type": "text",
                "value": f"Total TVA: {total_tva / 100:.2f} EUR",
                "align": "left",
            })

    # --- QR code ---
    # Le type « qrCode » et la cle « modulesize » sont ceux que lit
    # l'application Android (laboutik/static/js/manageSunmiPrint.js,
    # sunmiInnerPrint) : une commande d'un autre type y est ignoree sans erreur.
    # / Type "qrCode" and key "modulesize" are what the Android app reads; any
    #   other type is silently skipped.
    qrcode_text = ticket_data.get("qrcode")
    if qrcode_text:
        commands.append({
            "type": "qrCode",
            "value": qrcode_text,
            "modulesize": 5,
            "align": "center",
        })

    # --- Pied de page ---
    # / Footer
    footer_lines = ticket_data.get("footer", [])
    for footer_line in footer_lines:
        commands.append({
            "type": "text",
            "value": footer_line,
            "align": "center",
        })

    # --- Coupe papier ---
    # / Paper cut
    commands.append({"type": "cut"})

    return commands


class SunmiInnerBackend(PrinterBackend):
    """
    Backend pour les imprimantes Sunmi integrees dans la tablette (type SI).
    Envoie des commandes JSON via le channel layer Redis au PrinterConsumer.
    / Backend for printers built into the Sunmi tablet (type SI).
    Sends JSON commands via the Redis channel layer to PrinterConsumer.

    LOCALISATION : laboutik/printing/sunmi_inner.py
    """

    def can_print(self, printer):
        """
        L'imprimante doit etre active, et la tablette qui la porte doit etre connue : sans
        elle, personne n'ecoute le canal et le ticket se perdrait sans erreur.
        / The printer must be active and its host tablet known, or nobody would listen.
        """
        if not printer.active:
            return (False, "Imprimante desactivee.")
        if printer.host_id is None:
            return (
                False,
                "Choisissez la tablette qui porte cette imprimante, sur sa fiche.",
            )
        return (True, None)

    def print_ticket(self, printer, ticket_data):
        """
        Convertit le ticket_data en commandes JSON et les envoie
        au PrinterConsumer via le channel layer Redis.
        / Converts ticket_data to JSON commands and sends them
        to PrinterConsumer via the Redis channel layer.
        """
        # Convertir le ticket_data en commandes JSON
        # / Convert ticket_data to JSON commands
        commands = ticket_data_to_json_commands(ticket_data)

        # Envoyer les commandes au canal Redis de l'imprimante.
        #
        # Le canal porte le nom du lieu (le schema du tenant). Redis est partage par tous
        # les lieux : sans ce cloisonnement, un abonne d'un autre lieu recevrait ce ticket.
        # La tache Celery qui nous appelle tourne dans un schema_context, donc
        # connection.schema_name est bien celui du lieu qui imprime.
        # / Send commands to the printer's Redis channel. The channel carries the venue name
        # (tenant schema): Redis is shared across venues.
        group_name = nom_du_groupe_websocket(connection.schema_name, printer.uuid)
        channel_layer = get_channel_layer()

        try:
            async_to_sync(channel_layer.group_send)(
                group_name,
                {
                    "type": "print.ticket",
                    "commands": commands,
                },
            )
            logger.info(
                f"[PRINT] Inner OK — printer={printer.name} "
                f"group={group_name} commands={len(commands)}"
            )
            return {"ok": True}
        except Exception as exc:
            error_message = f"Erreur channel layer : {exc}"
            logger.error(f"[PRINT] Inner erreur — {error_message}")
            return {"ok": False, "error": error_message}

    def print_test(self, printer):
        """
        Envoie un ticket de test via WebSocket.
        / Sends a test ticket via WebSocket.
        """
        now = timezone.now()
        ticket_data = {
            "header": {
                "title": "TEST IMPRESSION INNER",
                "subtitle": printer.name,
                "date": now.strftime("%d/%m/%Y %H:%M"),
            },
            "articles": [],
            "total": {},
            "qrcode": None,
            "footer": ["Impression de test OK"],
        }
        return self.print_ticket(printer, ticket_data)
