import logging
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
# from typing import Any, Dict, Optional, List  # code mort : EventQuickCreateSerializer

import stripe
from django.db import connection
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _, activate, ngettext
from django_tenants.utils import tenant_context, schema_context
from rest_framework import serializers

# from Administration.utils import clean_html as admin_clean_html  # code mort : EventQuickCreateSerializer
from ApiBillet.serializers import get_or_create_price_sold, dec_to_int
from AuthBillet.models import TibilletUser, Wallet
from AuthBillet.utils import get_or_create_user
from BaseBillet.models import Event, PostalAddress, Tag, Configuration
from BaseBillet.models import Price, Product, OptionGenerale, Membership, Paiement_stripe, LigneArticle, Reservation, \
    PriceSold, Ticket, ProductFormField, PromotionalCode, PaymentMethod, SaleOrigin, PRIX_VENDU_MAXIMUM
from BaseBillet.models_vente import Vente
from BaseBillet.services_vente import (
    ajouter_article,
    encaisser_vente,
    obtenir_ou_creer_produit_vendu,
    ouvrir_vente,
)
from BaseBillet.tasks import send_membership_pending_admin, send_membership_pending_user
from Customers.etat_des_migrations import schema_est_entierement_migre
from Customers.models import Client, Domain
from MetaBillet.models import WaitingConfiguration
from PaiementStripe.views import CreationPaiementStripe
from fedow_connect.fedow_api import FedowAPI
from fedow_connect.utils import dround
from laboutik.views import _taux_tva_de_la_ligne_de_caisse
from root_billet.models import RootConfiguration

from TiBillet.identifiants_pour_les_logs import uuid_court

logger = logging.getLogger(__name__)

# Quantité maximum d'un tarif dans une demande de billets (parcours direct et panier).
# Elle est contrôlée AVANT la conversion en entier : convertir un nombre comme « 1e999999999 »
# bloquerait le serveur de longues secondes, et le parcours direct est ouvert sans compte.
# / Maximum quantity of one price in a ticket request, checked BEFORE converting to int:
# converting "1e999999999" would block the server for a long time.
QUANTITE_MAXIMUM_PAR_TARIF = 9999


def build_custom_form_from_request(req_data, products, prefix: str = 'form__'):
    """
    Factorized validator for dynamic custom forms based on ProductFormField.
    - req_data: request.data or a plain dict-like object; may be a QueryDict with getlist().
    - products: iterable of Product for which to load ProductFormField definitions.
    - prefix: key prefix expected in the payload (default: 'form__').
    Returns: dict of validated values; raises serializers.ValidationError with field-key mapping on error.
    """
    # Collect ProductFormField for the provided products
    custom_form = {}
    try:
        product_fields_qs = ProductFormField.objects.filter(product__in=list(products))
    except Exception:
        product_fields_qs = []

    for ff in product_fields_qs:
        name = ff.name
        key = f"{prefix}{name}"

        # Robust lookup: try primary name, then UUID, then current label slug
        if key not in req_data:
            alt_keys = [f"{prefix}{ff.uuid}", f"{prefix}{slugify(ff.label)[:64]}"]
            for ak in alt_keys:
                if ak in req_data:
                    key = ak
                    break

        # Use label as the JSON key; fallback to name if label is empty
        label_key = (ff.label or '').strip() or name
        # MULTI SELECT → normalize to list
        if ff.field_type == ProductFormField.FieldType.MULTI_SELECT:
            if hasattr(req_data, 'getlist'):
                value_list = req_data.getlist(key)
            else:
                v = req_data.get(key)
                if v in [None, '']:
                    value_list = []
                elif isinstance(v, list):
                    value_list = v
                else:
                    value_list = [v]

            # Required
            if ff.required and not value_list:
                raise serializers.ValidationError({key: [_('This field is required.')]})

            # Validate options
            if value_list:
                invalid = [val for val in value_list if ff.options and val not in ff.options]
                if invalid:
                    raise serializers.ValidationError({key: [_('Invalid choice.')]})

            if value_list:
                if label_key in custom_form:
                    # Duplicate label collision across fields -> put error on current request key
                    raise serializers.ValidationError({key: [_('Duplicate field label. Please change the label.')]})
                custom_form[label_key] = value_list
            continue

        # SINGLE SELECT (dropdown) or RADIO SELECT → scalar
        if ff.field_type in (ProductFormField.FieldType.SINGLE_SELECT, ProductFormField.FieldType.RADIO_SELECT):
            value = req_data.get(key)
            if ff.required and value in [None, '']:
                raise serializers.ValidationError({key: [_('This field is required.')]})
            if value not in [None, '']:
                if ff.options and value not in ff.options:
                    raise serializers.ValidationError({key: [_('Invalid choice.')]})
                if label_key in custom_form:
                    raise serializers.ValidationError({key: [_('Duplicate field label. Please change the label.')]})
                custom_form[label_key] = value
            continue

        # BOOLEAN → always store boolean (default False if not sent)
        if ff.field_type == ProductFormField.FieldType.BOOLEAN:
            raw = req_data.get(key)
            bool_val = False
            if raw is not None:
                sval = str(raw).lower()
                bool_val = sval in ('1', 'true', 'on', 'yes', 'y')
            if ff.required and not bool_val:
                raise serializers.ValidationError({key: [_('This field is required.')]})
            if label_key in custom_form:
                raise serializers.ValidationError({key: [_('Duplicate field label. Please change the label.')]})
            custom_form[label_key] = bool_val
            continue

        # DATE ou DATE ET HEURE : le navigateur envoie une chaîne ISO.
        # Date : « 2026-12-12 ». Date et heure : « 2026-12-12T14:30 » (sans fuseau).
        # On vérifie que la chaîne est bien une date, puis on la range telle quelle.
        # La garder au format ISO permet de la remettre dans le champ pour la modifier.
        # / DATE or DATETIME: the browser sends an ISO string. Checked, then stored as is.
        if ff.field_type in (ProductFormField.FieldType.DATE, ProductFormField.FieldType.DATETIME):
            value = (req_data.get(key) or '').strip()
            if ff.required and not value:
                raise serializers.ValidationError({key: [_('This field is required.')]})
            if value:
                try:
                    if ff.field_type == ProductFormField.FieldType.DATE:
                        date.fromisoformat(value)
                    else:
                        datetime.fromisoformat(value)
                except ValueError:
                    raise serializers.ValidationError({key: [_("Date invalide.")]})
                if label_key in custom_form:
                    raise serializers.ValidationError({key: [_('Duplicate field label. Please change the label.')]})
                custom_form[label_key] = value
            continue

        # Default (text areas, etc.) → scalar
        value = req_data.get(key)
        if ff.required and value in [None, '']:
            raise serializers.ValidationError({key: [_('This field is required.')]})
        if value not in [None, '']:
            if label_key in custom_form:
                raise serializers.ValidationError({key: [_('Duplicate field label. Please change the label.')]})
            custom_form[label_key] = value

    return custom_form


class ContactValidator(serializers.Serializer):
    # Pas de champ email : l'adresse est celle du compte connecté (voir HomeViewset.contact).
    # / No email field: the address is the logged-in account's (see HomeViewset.contact).
    subject = serializers.CharField()
    message = serializers.CharField()


class TagValidator(serializers.Serializer):
    tags = serializers.PrimaryKeyRelatedField(source="slug", queryset=Tag.objects.all(), many=True)


class LoginEmailValidator(serializers.Serializer):
    email = serializers.EmailField()


class TicketCreator():

    def __init__(self, reservation: Reservation, products_dict: dict, promo_code: PromotionalCode = None, custom_amounts: dict = None,
                 sale_origin: str = SaleOrigin.LESPASS,
                 create_checkout: bool = True,
                 paid_externally: bool = False, external_payment_method: str = None,
                 vente=None,
                 encaisser_la_vente_gratuite: bool = True,
                 identifiants_des_passes: dict = None):

        self.products_dict = products_dict
        self.reservation = reservation
        self.user = reservation.user_commande
        self.promo_code = promo_code
        self.custom_amounts = custom_amounts or {}
        # Source de vente (ex: LESPASS, API) / Sale source (e.g., LESPASS, API)
        self.sale_origin = sale_origin

        # Si False, __init__ ne décide pas du paiement (ni checkout Stripe, ni validation
        # à 0 €). Utilisé par CommandeService.materialiser() qui consolide toutes les
        # LigneArticle puis crée UN SEUL checkout Stripe pour la commande entière.
        # / If False, __init__ does not handle payment (no checkout, no 0 € validation).
        # Used by CommandeService.materialiser() which consolidates all
        # LigneArticle then creates ONE Stripe checkout for the entire order.
        self.create_checkout = create_checkout

        # Billet déjà payé ailleurs (ex : en caisse LaBoutik).
        # Le paiement a eu lieu hors ligne : espèce ou carte bancaire au comptoir.
        # Dans ce cas, on ne crée pas de checkout Stripe.
        # La vente est enregistrée directement comme valide.
        # / Ticket already paid elsewhere (e.g., LaBoutik cash register).
        self.paid_externally = paid_externally
        self.external_payment_method = external_payment_method

        # La vente (BaseBillet/models_vente.py) qui reçoit les billets à payer par Stripe.
        # - None et create_checkout=True : TicketCreator ouvre SA vente, juste avant la
        #   première ligne à payer (method_B). Un paiement Stripe = une vente (R5).
        # - Une vente passée par l'appelant : les billets y sont ajoutés. Le panier
        #   (CommandeService, create_checkout=False) passe toujours la vente de sa commande.
        # - None et create_checkout=False : les lignes sont écrites sans vente. Aucun
        #   chemin de production ne l'utilise ; il reste pour les appels sans vente
        #   (tests) et sera retiré en fiche H.
        # / The sale that receives the tickets: opened here when None and
        # create_checkout=True; passed by the caller (the cart always passes its order's
        # sale). None with create_checkout=False: no production path; kept for calls
        # without a sale (tests), removed in sheet H.
        self.vente = vente

        # Réservation à 0 € (pas de Stripe) : la vente est encaissée à 0 après la dernière
        # ligne, jamais avant (une vente encaissée ne reçoit plus d'article).
        # - True : TicketCreator écrit la dernière ligne, il encaisse lui-même ;
        # - False : l'appelant écrit encore des lignes dans cette vente après TicketCreator
        #   (l'API v2 ajoute ses « réservations gratuites ») : c'est lui qui encaisse.
        # / 0 € reservation: the sale is settled at 0 after the LAST line. False when the
        # caller still writes lines into this sale after TicketCreator: it settles itself.
        self.encaisser_la_vente_gratuite = encaisser_la_vente_gratuite

        # Pass : {uuid du tarif pass: [un UUID par pass acheté]}, donné par l'appelant
        # (services_pass.deplier_le_pass) et identique pour chaque événement du pass.
        # / Pass: {pass price uuid: [one UUID per pass]}, the same for every pass event.
        self.identifiants_des_passes = identifiants_des_passes or {}

        # La liste des objets a vendre pour la création du paiement stripe
        self.list_line_article_sold = []

        # Si checkout existe, on va demander le paiement en front.
        # Sinon, on envoie la confirmation par mail
        self.checkout_link = None
        self.tickets = []

        for product, prices_dict in products_dict.items():
            product: Product
            trigger_name = f"method_{product.categorie_article}"
            trigger = getattr(self, trigger_name)
            self.tickets = trigger(prices_dict)

        # Réservation qui ne contient QUE des « réservations gratuites » : elle passe au statut
        # gratuit UNE seule fois, après tous ses produits. Ce passage active et envoie tous ses
        # billets (machine à états, signals.py) : le poser à chaque produit les enverrait une
        # fois par produit. Seulement si ce TicketCreator décide lui-même du paiement
        # (create_checkout) : au panier, CommandeService décide pour toute la Commande (le
        # panier peut appeler plusieurs TicketCreator sur la même réservation). Si un produit
        # payant accompagne les réservations gratuites, le paiement décide (plus bas) : les
        # billets gratuits partent avec les billets payés, après le paiement.
        # / Free-bookings-only reservation: free status set ONCE, after all products.
        reservation_ne_contient_que_des_reservations_gratuites = bool(products_dict)
        for produit in products_dict:
            if produit.categorie_article != Product.FREERES:
                reservation_ne_contient_que_des_reservations_gratuites = False
        if self.create_checkout and reservation_ne_contient_que_des_reservations_gratuites:
            # Toujours `FA` : la réservation vient d'une personne connectée (compte forcément
            # activé) ou de l'API v2, à qui l'on fait confiance.
            # / Always FA: the reservation comes from a logged-in person or the trusted API v2.
            reservation.status = Reservation.FREERES_USERACTIV
            reservation.save()

        # Methode Action : evenement benevolat SANS produit reservable.
        # On ne cree la "place benevole" via method_A QUE si aucun produit
        # n'a ete traite par la boucle ci-dessus. Sinon, un sous-evenement
        # (categorie forcee a ACTION car il a un parent) qui possede AUSSI
        # un produit billet generait DEUX tickets : le bon (via la boucle)
        # et un second vide sans pricesold (via method_A).
        # / Volunteering event WITHOUT a bookable product. We only create the
        # "volunteer slot" via method_A if the loop above handled no product.
        # Otherwise a sub-event (category forced to ACTION because it has a
        # parent) that ALSO has a ticket product would create TWO tickets:
        # the correct one (loop) and an empty one without pricesold (method_A).
        if reservation.event.categorie == Event.ACTION and not products_dict:
            self.tickets = self.method_A()

        # Vente payée en caisse avec des billets payés : method_B a validé la réservation.
        # Les billets des « réservations gratuites » de la même réservation (method_F, créés
        # non actifs) sont activés avec eux, quel que soit l'ordre des produits.
        # / Paid at the POS with paid tickets: activate the free-booking tickets too,
        # whatever the product order.
        if self.paid_externally and self.list_line_article_sold:
            reservation.tickets.filter(status=Ticket.NOT_ACTIV).update(status=Ticket.NOT_SCANNED)

        # Paiement de la réservation, décidé une seule fois, après tous les produits :
        # - des lignes à payer (total > 0) : UN checkout Stripe pour toute la réservation ;
        # - toutes les lignes à 0 € : pas de Stripe, la réservation est validée comme une
        #   réservation gratuite (même règle que le panier : un total nul ne passe jamais
        #   par Stripe).
        # Si create_checkout=False, l'appelant (CommandeService) crée lui-même un seul
        # paiement pour toutes les lignes du panier.
        # / Payment decided once, after all products: one Stripe checkout if the total is
        # positive, free validation at 0 €. With create_checkout=False, CommandeService pays.
        if self.create_checkout and not self.paid_externally and self.list_line_article_sold:
            montant_total_en_centimes = 0
            for ligne_vendue in self.list_line_article_sold:
                montant_total_en_centimes += ligne_vendue.total_ttc
            if montant_total_en_centimes > 0:
                self.checkout_link = self.get_checkout_stripe()
            else:
                self.valider_une_reservation_a_zero_euro()

    def valider_une_reservation_a_zero_euro(self):
        """
        Réservation dont toutes les lignes valent 0 € : pas de paiement Stripe.
        Les lignes passent « payées » en « offert », comme une vente payée : la machine à
        états lance trigger_B (envoi de la vente à LaBoutik), qui les passe « validées ».
        Puis la réservation passe au statut gratuit validé (FA) : la machine à états active
        les billets et les envoie par mail.
        Enfin la vente est encaissée à 0 (REGLEE, numérotée, aucun règlement), sauf si
        l'appelant écrit encore des lignes dans cette vente (`encaisser_la_vente_gratuite`).
        / Reservation where every line is 0 €: no Stripe. Lines go "paid" as "free", so
        trigger_B sends the sale to LaBoutik and sets them valid. Then the free status
        activates and mails the tickets. Finally the sale is settled at 0, unless the
        caller still writes lines into it.
        """
        reservation: Reservation = self.reservation
        for ligne_vendue in self.list_line_article_sold:
            ligne_vendue.status = LigneArticle.PAID
            ligne_vendue.payment_method = PaymentMethod.FREE
            ligne_vendue.save(update_fields=["status", "payment_method"])

        # Toujours `FA` : la réservation vient d'une personne connectée (compte forcément
        # activé) ou de l'API v2, à qui l'on fait confiance.
        # / Always FA: the reservation comes from a logged-in person or the trusted API v2.
        reservation.status = Reservation.FREERES_USERACTIV
        reservation.save()

        # Une vente gratuite est une opération enregistrée : encaissée à 0, numérotée.
        # / A free sale is a recorded operation: settled at 0, numbered.
        if self.encaisser_la_vente_gratuite and self.vente is not None:
            encaisser_vente(self.vente)

    def _identifiants_des_passes_pour_ce_tarif(self, price, qty):
        """
        L'identifiant de pass de chaque billet : None pour un tarif normal, ceux de
        l'appelant pour un pass. Un pass sans ses identifiants est refusé : il ne
        fabriquerait qu'un billet sur plusieurs.
        / Each ticket's pass id: None for a normal price, the caller's ids for a pass.

        LOCALISATION : BaseBillet/validators.py
        """
        if not price.product.est_un_pass:
            identifiants_vides = []
            for _numero_du_billet in range(int(qty)):
                identifiants_vides.append(None)
            return identifiants_vides

        identifiants_des_passes = self.identifiants_des_passes.get(price.uuid)
        if identifiants_des_passes is None or len(identifiants_des_passes) != int(qty):
            raise serializers.ValidationError(
                _("Un pass se vend pour tous ses événements à la fois.")
            )
        return identifiants_des_passes

    def _prix_de_cet_evenement_dans_le_pass(self, price, event):
        """
        Le prix de la ligne du pass pour cet événement. Refuse un événement hors du pass.
        / The pass line price for this event; refuses an event outside the pass.

        LOCALISATION : BaseBillet/validators.py
        """
        ligne_du_pass = price.product.evenements_du_pass.filter(evenement=event).first()
        if ligne_du_pass is None:
            raise serializers.ValidationError(
                _("Cet événement ne fait pas partie du pass.")
            )
        return ligne_du_pass.prix

    # Methode ACTION
    def method_A(self, prices_dict=None):
        reservation: Reservation = self.reservation
        #     import ipdb; ipdb.set_trace()
        ticket = Ticket.objects.create(
            status=Ticket.NOT_ACTIV,
            reservation=reservation,
            first_name=self.user.first_name,
            last_name=self.user.last_name,
        )
        # Toujours `FA` : la réservation vient d'une personne connectée (compte forcément
        # activé) ou de l'API v2, à qui l'on fait confiance.
        # / Always FA: the reservation comes from a logged-in person or the trusted API v2.
        reservation.status = Reservation.FREERES_USERACTIV
        reservation.save()
        return [ticket, ]

    # FREERES : réservation gratuite
    def method_F(self, prices_dict):
        reservation: Reservation = self.reservation
        tickets = []

        for price, qty in prices_dict.items():
            price: Price
            qty: int

            # Recherche ou création du produit vendu
            # On est sur une reservation gratuite, on va pas chercher de paiement
            productsold = obtenir_ou_creer_produit_vendu(
                produit=price.product,
                evenement=reservation.event,
            )
            pricesold, created = PriceSold.objects.get_or_create(
                productsold=productsold,
                prix=price.prix,
                price=price,
            )

            identifiants_des_passes = self._identifiants_des_passes_pour_ce_tarif(price, qty)

            # Fabrication d'un ticket par qty
            # Le billet d'une réservation gratuite est créé « non actif » (Ticket.NOT_ACTIV).
            # Il devient valide quand la réservation est validée (gratuite ou payée) :
            # la machine à états (BaseBillet/signals.py, reservation_paid) passe alors le
            # billet en NOT_SCANNED et l'envoie par mail.
            # / A free-booking ticket starts NOT_ACTIV; reservation_paid activates and mails
            # it once the reservation is validated (free or paid).
            for i in range(int(qty)):
                ticket = Ticket.objects.create(
                    status=Ticket.NOT_ACTIV,
                    reservation=reservation,
                    pricesold=pricesold,
                    pass_vendu=identifiants_des_passes[i],
                    # first_name=customer.get('first_name'),
                    # last_name=customer.get('last_name'),
                )
                tickets.append(ticket)

        # Le statut gratuit est posé UNE seule fois, après tous les produits, dans __init__.
        # / The free status is set ONCE, after all products, in __init__.
        return tickets

    def method_B(self, prices_dict):
        # Les lignes écrites plus bas prennent leur TVA par `_taux_tva_de_la_ligne_de_caisse` :
        # même règle de TVA que la caisse, le QR code et la tireuse.
        # / The lines below take their VAT from the register's rule (QR code, beer tap too).

        reservation: Reservation = self.reservation
        tickets = []
        for price_generique, qty in prices_dict.items():
            price_generique: Price
            qty: int

            # Gerer les produits nominatifs ?
            # product: Product = price_generique.product
            # if product.nominative:
            #     for customer in price_object.get('customers'):

            event = reservation.event

            # Un code promo est lie a UN produit. Une reservation peut contenir plusieurs
            # produits : le code ne s'applique qu'aux tarifs de son produit. Les autres
            # tarifs restent au plein prix et leur ligne ne porte aucun code.
            # / A promo code is linked to ONE product: it only applies to that product's prices.
            code_promo_de_ce_tarif = None
            if self.promo_code and self.promo_code.product_id == price_generique.product_id:
                code_promo_de_ce_tarif = self.promo_code

            montant_du_billet = self.custom_amounts.get(price_generique.uuid)

            # Pass : le billet coûte le prix de sa ligne, sans code promo. Pass à prix
            # libre : l'appelant donne la part de cet événement dans custom_amounts
            # (services_pass.repartir_le_montant_du_pass).
            # / Pass: line price, no promo code; free-price pass: the caller gives the share.
            if price_generique.product.est_un_pass:
                if montant_du_billet is None:
                    montant_du_billet = self._prix_de_cet_evenement_dans_le_pass(price_generique, event)
                code_promo_de_ce_tarif = None
            identifiants_des_passes = self._identifiants_des_passes_pour_ce_tarif(price_generique, qty)

            # Création de l'objet article à vendre, avec la liaison event.
            # On passe de prix générique (ex : Billet a 10€ a l'objet Billet pour evenement a 10€)
            pricesold: PriceSold = get_or_create_price_sold(
                price_generique,
                event=event,
                promo_code=code_promo_de_ce_tarif,
                custom_amount=montant_du_billet)

            # Cas du billet déjà payé ailleurs (ex : en caisse LaBoutik).
            # Le client a payé au comptoir : espèce ou carte bancaire.
            # On enregistre la vente directement comme valide.
            # La création directe en VALID ne déclenche pas la machine à état
            # (signals.pre_save_signal_status ignore _state.adding=True).
            # Donc pas de renvoi de la vente vers LaBoutik : pas de boucle.
            # La ligne est l'article d'une vente, ouverte avant la première ligne (origine
            # = celle des lignes, client = l'acheteur). Le règlement au moyen déclaré et
            # l'encaissement sont faits par l'appelant, après la dernière ligne : l'API v2
            # (api_v2/serializers.py, ReservationCreateSerializer.create).
            # / Ticket already paid elsewhere (e.g., LaBoutik POS):
            # / create the sale line as VALID, no Stripe checkout, no state machine loop.
            # / The line is an item of a sale opened before the first line; the caller
            # (API v2) adds the declared payment and settles the sale.
            if self.paid_externally:
                moyen_declare = self.external_payment_method or PaymentMethod.UNKNOWN
                if self.vente is None:
                    self.vente = ouvrir_vente(
                        origine=self.sale_origin,
                        nature=Vente.Nature.VENTE,
                        client=self.user,
                    )
                line_article = ajouter_article(
                    self.vente,
                    pricesold=pricesold,
                    quantite=qty,
                    prix_unitaire=dec_to_int(pricesold.prix),
                    taux_tva=_taux_tva_de_la_ligne_de_caisse(
                        price_generique.product, moyen_declare
                    ),
                    payment_method=moyen_declare,
                    promotional_code=code_promo_de_ce_tarif,
                    sale_origin=self.sale_origin,
                    reservation=reservation,
                    status=LigneArticle.VALID,
                )
                self.list_line_article_sold.append(line_article)

                # Le billet est payé : il est directement valide, prêt à être scanné.
                # / Ticket is paid: directly valid, ready to be scanned.
                for numero_du_billet in range(int(qty)):
                    ticket = Ticket.objects.create(
                        status=Ticket.NOT_SCANNED,
                        reservation=reservation,
                        pricesold=pricesold,
                        pass_vendu=identifiants_des_passes[numero_du_billet],
                    )
                    tickets.append(ticket)
                continue

            # Ligne comptable de la vente, liee a la reservation
            # / Accounting line for the sale, linked to reservation
            if self.vente is None and self.create_checkout:
                # La vente naît avec la première ligne à payer, AVANT elle : la ligne
                # est écrite dans la vente, en un seul INSERT.
                # / The sale is opened right before the first line to pay.
                self.vente = ouvrir_vente(
                    origine=self.sale_origin,
                    nature=Vente.Nature.VENTE,
                    client=self.user,
                )

            if self.vente is None:
                # Ligne sans vente. Aucun chemin de production n'arrive ici : un
                # producteur direct ouvre sa vente juste au-dessus, le panier passe la
                # sienne. Reste pour les appels sans vente (tests) ; retiré en fiche H.
                # / Line without a sale: no production path reaches it (direct producers
                # open theirs, the cart passes its own). Kept for tests; removed in H.
                line_article = LigneArticle.objects.create(
                    pricesold=pricesold,
                    amount=dec_to_int(pricesold.prix),
                    payment_method=PaymentMethod.STRIPE_NOFED,
                    qty=qty,
                    promotional_code=code_promo_de_ce_tarif,
                    sale_origin=self.sale_origin,
                    reservation=reservation,
                )
            else:
                # La même ligne, écrite par le service de vente dans la vente : montants
                # entiers et TVA (celle du produit, sinon celle du lieu).
                # / The same line, written by the sale service into the sale.
                line_article = ajouter_article(
                    self.vente,
                    pricesold=pricesold,
                    quantite=qty,
                    prix_unitaire=dec_to_int(pricesold.prix),
                    taux_tva=_taux_tva_de_la_ligne_de_caisse(
                        price_generique.product, PaymentMethod.STRIPE_NOFED
                    ),
                    payment_method=PaymentMethod.STRIPE_NOFED,
                    promotional_code=code_promo_de_ce_tarif,
                    sale_origin=self.sale_origin,
                    reservation=reservation,
                )
            self.list_line_article_sold.append(line_article)

            # Création des tickets en mode non payé
            for i in range(int(qty)):
                ticket = Ticket.objects.create(
                    status=Ticket.CREATED,  # not yet paid
                    reservation=reservation,
                    pricesold=pricesold,
                    pass_vendu=identifiants_des_passes[i],
                    # first_name=customer.get('first_name'),
                    # last_name=customer.get('last_name'),
                )
                tickets.append(ticket)

        # Billet payé en caisse : pas de checkout Stripe.
        # On valide la réservation. Le save() déclenche la machine à état
        # qui enverra le billet par mail (au client ou à l'email de la caisse).
        # / Paid at the POS: no Stripe checkout, validate the reservation.
        if self.paid_externally:
            reservation.status = Reservation.VALID
            reservation.save()
            return tickets

        # Le paiement (checkout Stripe, ou validation à 0 €) est décidé UNE fois pour toute
        # la réservation, après tous les produits : voir __init__.
        # / Payment (Stripe checkout, or 0 € validation) is decided ONCE for the whole
        # reservation, after all products: see __init__.

        # Set tickets as not activ, because else they are not mark as "Ticket.NOT_SCANNED" in the signal "reservation_paid"
        reservation.tickets.all().update(status=Ticket.NOT_ACTIV)


        return tickets

    def get_checkout_stripe(self):
        reservation: Reservation = self.reservation
        tenant = connection.tenant
        # Création du checkout stripe
        metadata = {
            'reservation': f'{reservation.uuid}',
            'tenant': f'{tenant.uuid}',
        }

        # Création de l'objet paiement stripe en base de donnée
        new_paiement_stripe = CreationPaiementStripe(
            user=reservation.user_commande,
            liste_ligne_article=self.list_line_article_sold,
            metadata=metadata,
            reservation=reservation,
            source=Paiement_stripe.FRONT_BILLETTERIE,
            success_url=f"stripe_return/",
            cancel_url=f"stripe_return/",
            absolute_domain=f"https://{tenant.get_primary_domain()}/event/",
            vente=self.vente,
        )

        if not new_paiement_stripe.is_valid():
            raise serializers.ValidationError(_(f'checkout strip not valid'))

        paiement_stripe: Paiement_stripe = new_paiement_stripe.paiement_stripe_db
        paiement_stripe.lignearticles.all().update(status=LigneArticle.UNPAID)

        reservation.tickets.all().update(status=Ticket.NOT_ACTIV)

        reservation.paiement = paiement_stripe
        reservation.status = Reservation.UNPAID
        reservation.save()

        logger.debug(f"get_checkout_stripe OK : {new_paiement_stripe.checkout_session.stripe_id}")
        return new_paiement_stripe.checkout_session.url


class ReservationValidator(serializers.Serializer):
    email = serializers.EmailField()
    # to_mail = serializers.BooleanField(default=True, required=False)
    # Pas de filtre de date dans le queryset : il serait calculé une seule fois, au chargement
    # du module. La vente est contrôlée à chaque requête dans validate_event.
    # / No date filter in the queryset (it would be computed once, at import time).
    event = serializers.PrimaryKeyRelatedField(queryset=Event.objects.all())
    options = serializers.PrimaryKeyRelatedField(queryset=OptionGenerale.objects.all(), many=True, allow_null=True,
                                                 required=False)
    datetime = serializers.DateTimeField(required=False)
    promotional_code = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def extract_products(self):
        """
        On vérifie ici :
            les objets produit et prix existent bien en DB et a une quantité valide
        """
        # Rercher des produits potentiels
        event = self.event
        products_dict = {}
        self.products = []  # Pour checker si un formulaire forbricks est présent
        self.custom_amounts = {} # Stockage des montants personnalisés par prix

        for product in event.products.all():
            # Un tarif archivé (« supprimé ») ne peut plus être réservé.
            # / An archived ("deleted") price can no longer be booked.
            for price in product.prices.filter(archived=False):
                # Un input possède l'uuid du prix ?
                price_key = str(price.uuid)
                if hasattr(self.initial_data, 'getlist'):
                    raw_vals = self.initial_data.getlist(price_key)
                else:
                    v = self.initial_data.get(price_key)
                    raw_vals = v if isinstance(v, list) else ([v] if v not in [None, ''] else [])

                if raw_vals:
                    # Prendre la dernière valeur non vide
                    raw_val = next((v for v in reversed(raw_vals) if v not in [None, '', 'null']), None)
                    if raw_val is None:
                        continue
                    
                    # Certains frontends envoient des nombres comme "15.00" → normaliser en int de manière sûre
                    try:
                        sval = str(raw_val).strip().replace(',', '.')
                        quantite_decimale = Decimal(sval)
                        # Infini, NaN ou démesuré (positif ou négatif) : refusé avant int()
                        # (voir QUANTITE_MAXIMUM_PAR_TARIF).
                        # / Infinite, NaN or huge (positive or negative): refused before int().
                        if (not quantite_decimale.is_finite()
                                or quantite_decimale > QUANTITE_MAXIMUM_PAR_TARIF
                                or quantite_decimale < -QUANTITE_MAXIMUM_PAR_TARIF):
                            raise ValueError(sval)
                        # Autoriser les décimales mais caster en entier (quantité)
                        qty = int(quantite_decimale)
                    except Exception:
                        raise serializers.ValidationError({price_key: [_('Invalid quantity.')]})

                    if qty <= 0:  # Skip zero or negative quantities
                        continue

                    if price.free_price:
                        # --- GESTION DU PRIX LIBRE / OPEN PRICE MANAGEMENT ---
                        # On cherche un montant spécifique au tarif : custom_amount_{uuid}
                        # We look for a rate-specific amount: custom_amount_{uuid}
                        custom_amount_key = f"custom_amount_{price.uuid}"
                        
                        # Récupération de la valeur brute (on supporte QueryDict ou dict classique)
                        # Retrieve raw value (QueryDict or plain dict supported)
                        if hasattr(self.initial_data, 'get'):
                            raw_custom = self.initial_data.get(custom_amount_key)
                        else:
                            raw_custom = self.initial_data.get(custom_amount_key)

                        if raw_custom not in [None, '', 'null']:
                            try:
                                # Conversion en Decimal (supporte virgule et point)
                                # Convert to Decimal (supports comma and dot)
                                amount = Decimal(str(raw_custom).replace(',', '.'))

                                # Stripe interdit les montants entre 0.01€ et 0.49€.
                                # Seuls 0€ (gratuit) ou >= 0.50€ sont acceptés.
                                # Stripe rejects amounts between €0.01 and €0.49 — only 0 or >= €0.50 allowed.
                                stripe_minimum = Decimal('0.50')
                                amount_is_positive_but_below_stripe_minimum = (
                                    Decimal('0') < amount < stripe_minimum
                                )
                                if amount_is_positive_but_below_stripe_minimum:
                                    raise serializers.ValidationError({
                                        custom_amount_key: [_('The amount must be 0 (free) or at least €0.50.')]
                                    })

                                # Validation du montant minimum / Minimum amount validation
                                # Le minimum d'un tarif à prix libre peut valoir 0 € : on compare TOUJOURS, sans
                                # tester « if price.prix » d'abord. Decimal("0") est faux en Python : ce test laissait
                                # passer les montants négatifs, qui rendaient la commande gratuite.
                                # / A free price minimum can be 0 €: always compare. Decimal("0") is falsy in Python,
                                # so testing it first let negative amounts through and made the order free.
                                if amount < price.prix:
                                    raise serializers.ValidationError({
                                        custom_amount_key: [_('The amount must be greater than the minimum amount.')]
                                    })

                                # Validation du montant maximum / Maximum amount validation
                                if amount > PRIX_VENDU_MAXIMUM:
                                    raise serializers.ValidationError({
                                        custom_amount_key: [_('The amount is too high.')]
                                    })
                                
                                self.custom_amounts[price.uuid] = amount
                                
                            except (TypeError, ValueError, InvalidOperation):
                                raise serializers.ValidationError({custom_amount_key: [_('Invalid amount.')]})
                            except serializers.ValidationError:
                                raise
                            except Exception:
                                raise serializers.ValidationError({custom_amount_key: [_('Invalid amount.')]})

                    self.products.append(product)
                    if products_dict.get(product):
                        # On ajoute le prix a la liste des articles choisi
                        products_dict[product][price] = qty
                    else:
                        # Si le dict product n'existe pas :
                        products_dict[product] = {price: qty}

        return products_dict

    def validate_event(self, value):
        logger.info(f"validate event : {value}")
        self.event: Event = value

        # Front (réservation directe, action bénévole) : même règle que le panier, l'événement
        # doit encore être en vente (pas archivé, pas terminé).
        # API v2 et caisse : seulement la règle de date (pas terminé), sans contrôle archivé.
        # / Front: the event must still be on sale (same rule as the cart). API v2 and POS:
        # only the date rule (not over).
        sale_origin = self.context.get('sale_origin', SaleOrigin.LESPASS)
        if sale_origin == SaleOrigin.LESPASS:
            if self.event.n_est_plus_en_vente():
                raise serializers.ValidationError(_("Cet événement n'est plus en vente."))
        elif self.event.est_termine():
            raise serializers.ValidationError(_("Cet événement n'est plus en vente."))

        if self.event.complet():
            raise serializers.ValidationError(_("Cet événement est complet."))
        return value

    def validate_email(self, value):
        logger.info("validate email")
        if not hasattr(self, 'admin_created'):  # Si ça n'est pas un ticket créé dans l'admin :
            # On vérifie que l'utilisateur connecté et l'email correspondent bien.
            request = self.context.get('request')
            if request.user.is_authenticated:
                if request.user.email != value:
                    raise serializers.ValidationError(_("Cette adresse e-mail ne correspond pas au compte connecté."))

        self.user = get_or_create_user(value)
        return value

    def validate_options(self, value):
        # On check que les options sont bien dans l'event original.
        try:
            event: Event = self.event
        except Exception as e:
            logger.warning(f"validate_options : {e}")
            raise serializers.ValidationError(_(f'No event selected. Please retry.'))
        if value:
            for option in value:
                option: OptionGenerale
                if option not in list(set(event.options_checkbox.all()) | set(event.options_radio.all())):
                    raise serializers.ValidationError(
                        _("L'option « %(option)s » n'est pas proposée pour cet événement.") % {'option': option.name}
                    )
        return value

    def validate_promotional_code(self, value):
        """
        Validate promotional code if provided.
        The code must exist by name and will be fully validated in validate() 
        to ensure it's linked to a selected product.
        """
        # If empty or None, no validation needed (it's optional)
        if not value:
            return value

        # Check if promotional code exists by name
        try:
            promo_code = PromotionalCode.objects.get(name=value, is_active=True)
            if not promo_code.is_usable():
                raise serializers.ValidationError(_(f'Invalid or inactive promotional code.'))

            # Store for later validation in validate() method
            self.promo_code = promo_code
            logger.info(f"validate_promotional_code : {promo_code.name} found for product {promo_code.product.name}")
            return value
        except PromotionalCode.DoesNotExist:
            logger.warning(f"validate_promotional_code : {value} not found or inactive")
            raise serializers.ValidationError(_(f'Invalid or inactive promotional code.'))
        except PromotionalCode.MultipleObjectsReturned:
            logger.warning(f"validate_promotional_code : multiple codes with name {value}")
            raise serializers.ValidationError(_(f'Invalid promotional code.'))

    def validate(self, attrs):
        """
        On vérifie ici :
            Qu'il existe au moins un billet pour la reservation.
            Que les produits sont prévu par l'évent
            Que chaque maximum par user est respecté
            TODO: Que chaque billet possède un nom/prenom si le billet doit être nominatif
        """
        # Jamais l'e-mail dans les logs : on retire le champ « email » avant d'ecrire.
        # / Never the email in logs: the "email" field is removed before writing.
        attrs_sans_email = {cle: valeur for cle, valeur in attrs.items() if cle != "email"}
        logger.info(f"validate : {attrs_sans_email}")
        event = self.event

        if not hasattr(self, 'admin_created'):
            # Si ça n'est pas un ticket créé dans l'admin, on va chercher les produits dans le POST
            products_dict = self.extract_products()
        else:
            # c'est appellé depuis ADD de l'admin ticket
            products_dict = getattr(self, 'products_dict')

        user = self.user
        options = attrs.get('options')

        # Si c'est un event en mode resa en un clic
        total_ticket_qty = 1 if event.easy_reservation else 0

        # existe au moins un billet pour la reservation ?
        if not event.easy_reservation:
            if not products_dict or len(products_dict) < 1:
                raise serializers.ValidationError(_("Choisissez au moins un billet."))

        # Un pass fait une réservation par événement, dans une commande. Ce validateur
        # (réservation directe, API v2) n'en crée qu'une : le pass passe par le panier.
        # / A pass needs one reservation per event: it is bought via the cart.
        for product in products_dict:
            if product.est_un_pass:
                raise serializers.ValidationError(
                    _("Le pass « %(produit)s » s'achète par le panier : ajoutez-le au panier.")
                    % {'produit': product.name}
                )

        # Un tarif « Ne peut pas être vendu seul » exige au moins un billet d'un tarif non
        # coché dans le même envoi. Seulement pour la réservation directe du site : ni l'admin
        # (`admin_created`), ni l'API v2 ou la caisse (autre origine de vente).
        # / Accompanied-only prices need a non-accompanied ticket; site direct booking only.
        reservation_directe_du_site = (
            not hasattr(self, 'admin_created')
            and self.context.get('sale_origin', SaleOrigin.LESPASS) == SaleOrigin.LESPASS
        )
        if reservation_directe_du_site:
            from BaseBillet.services_panier import message_de_tarif_vendu_seul, tarif_vendu_seul_dans_l_achat

            lignes_d_achat = []
            for tarifs_demandes in products_dict.values():
                for tarif_demande in tarifs_demandes:
                    lignes_d_achat.append((event, tarif_demande))
            tarif_vendu_seul = tarif_vendu_seul_dans_l_achat(lignes_d_achat)
            if tarif_vendu_seul is not None:
                raise serializers.ValidationError(message_de_tarif_vendu_seul(*tarif_vendu_seul))

        # Validate promotional code is linked to a selected product
        if hasattr(self, 'promo_code'):
            promo_code = self.promo_code
            selected_products = list(products_dict.keys())
            if promo_code.product not in selected_products:
                logger.warning(f"Promotional code {promo_code.name} not linked to selected products")
                raise serializers.ValidationError(
                    _(f'The promotional code is not valid for the selected products.')
                )
            logger.info(f"Promotional code {promo_code.name} validated for product {promo_code.product.name}")

        if event.max_per_user_reached_on_this_event(user):
            raise serializers.ValidationError(
                _("Vous avez déjà atteint le nombre maximum de billets par personne pour cet événement.")
            )

        for product, price_dict in products_dict.items():
            # Si le maximum par user produit est déja atteint :
            if product.max_per_user_reached(user, event=event):
                raise serializers.ValidationError(
                    _("Vous avez déjà atteint le nombre maximum de billets « %(produit)s » par personne.")
                    % {'produit': product.name}
                )

            # les produits sont prévu par l'évent ?
            if product not in event.products.all():
                raise serializers.ValidationError(_(f'Invalid product.'))

            # Limite par personne du produit : billets déjà pris + billets demandés, comme le
            # panier (services_panier.validate_ticket_cart_limits).
            # / Product per-person limit: tickets already held + requested, as in the cart.
            if product.max_per_user:
                quantite_demandee_pour_ce_produit = 0
                for quantite_demandee in price_dict.values():
                    quantite_demandee_pour_ce_produit += quantite_demandee
                billets_deja_pris_pour_ce_produit = Ticket.objects.filter(
                    reservation__user_commande=user,
                    reservation__event=event,
                    pricesold__price__product=product,
                    status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED],
                ).count()
                if billets_deja_pris_pour_ce_produit + quantite_demandee_pour_ce_produit > product.max_per_user:
                    raise serializers.ValidationError(ngettext(
                        "Limite de %(max)s billet « %(produit)s » par personne. Demandés : %(demandes)s, déjà réservés : %(deja)s.",
                        "Limite de %(max)s billets « %(produit)s » par personne. Demandés : %(demandes)s, déjà réservés : %(deja)s.",
                        product.max_per_user,
                    ) % {
                        'max': product.max_per_user,
                        'produit': product.name,
                        'deja': billets_deja_pris_pour_ce_produit,
                        'demandes': quantite_demandee_pour_ce_produit,
                    })

            # chaque maximum par user est respecté ?
            for price, qty in price_dict.items():
                # Si l'user a déja reservé avant :
                if price.max_per_user_reached(user, event=event):
                    raise serializers.ValidationError(
                        _("Vous avez déjà atteint le nombre maximum de billets au tarif « %(tarif)s » par personne.")
                        % {'tarif': price.name}
                    )

                # Le stock du tarif doit pouvoir accueillir la quantité demandée
                # (vendus + en cours de paiement + demandés, voir Price.out_of_stock).
                # / The price stock must fit the requested quantity.
                if price.out_of_stock(event=event, quantite_demandee=qty):
                    raise serializers.ValidationError(
                        _("Plus assez de places au tarif « %(tarif)s ».") % {'tarif': price.name}
                    )

                # Limite par personne du tarif : billets déjà pris + billets demandés.
                # / Price per-person limit: tickets already held + requested.
                if price.max_per_user:
                    billets_deja_pris_pour_ce_tarif = Ticket.objects.filter(
                        reservation__user_commande=user,
                        reservation__event=event,
                        pricesold__price=price,
                        status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED],
                    ).count()
                    if billets_deja_pris_pour_ce_tarif + qty > price.max_per_user:
                        raise serializers.ValidationError(ngettext(
                            "Limite de %(max)s billet au tarif « %(tarif)s » par personne. Demandés : %(demandes)s, déjà réservés : %(deja)s.",
                            "Limite de %(max)s billets au tarif « %(tarif)s » par personne. Demandés : %(demandes)s, déjà réservés : %(deja)s.",
                            price.max_per_user,
                        ) % {
                            'max': price.max_per_user,
                            'tarif': price.name,
                            'deja': billets_deja_pris_pour_ce_tarif,
                            'demandes': qty,
                        })
                total_ticket_qty += qty

                # Check adhésion
                if price.adhesions_obligatoires.exists():
                    if not user.memberships.filter(
                        price__product__in=price.adhesions_obligatoires.all(),
                        deadline__gte=timezone.now(),
                    ).exists():
                        logger.warning(f"Adhesion requise manquante pour le tarif {price.name}")
                        noms_des_adhesions_requises = []
                        for adhesion_requise in price.adhesions_obligatoires.all():
                            noms_des_adhesions_requises.append(adhesion_requise.name)
                        raise serializers.ValidationError(
                            _("Le tarif « %(tarif)s » demande une adhésion à jour : %(adhesions)s.") % {
                                'tarif': price.name,
                                'adhesions': ", ".join(noms_des_adhesions_requises),
                            }
                        )

        # existe au moins un ticket validable pour la reservation ?
        if not total_ticket_qty > 0:
            raise serializers.ValidationError(_("Choisissez au moins un billet."))

        # Limite par personne de l'événement : billets déjà pris + billets demandés.
        # / Event per-person limit: tickets already held + requested.
        if event.max_per_user:
            billets_deja_pris_pour_cet_evenement = Ticket.objects.filter(
                reservation__user_commande=user,
                reservation__event=event,
                status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED],
            ).count()
            if billets_deja_pris_pour_cet_evenement + total_ticket_qty > event.max_per_user:
                raise serializers.ValidationError(ngettext(
                    "Limite de %(max)s billet par personne pour cet événement. Demandés : %(demandes)s, déjà réservés : %(deja)s.",
                    "Limite de %(max)s billets par personne pour cet événement. Demandés : %(demandes)s, déjà réservés : %(deja)s.",
                    event.max_per_user,
                ) % {
                    'max': event.max_per_user,
                    'deja': billets_deja_pris_pour_cet_evenement,
                    'demandes': total_ticket_qty,
                })


        # Vérification de la jauge
        valid_tickets_count = event.valid_tickets_count()
        under_purchase = event.under_purchase()
        if valid_tickets_count + total_ticket_qty + under_purchase > event.jauge_max:
            remains = event.jauge_max - valid_tickets_count - under_purchase
            if remains <= 0:
                raise serializers.ValidationError(_("Cet événement est complet."))
            raise serializers.ValidationError(ngettext(
                "Il ne reste que %(n)s place pour cet événement.",
                "Il ne reste que %(n)s places pour cet événement.",
                remains,
            ) % {'n': remains})

        # Vérification que l'utilisateur peut reserer une place s'il est déja inscrit sur un horaire
        if not Configuration.get_solo().allow_concurrent_bookings:
            start_this_event = event.datetime
            end_this_event = event.end_datetime
            if not end_this_event:
                end_this_event = start_this_event + timedelta(
                    hours=1)  # Si ya pas de fin sur l'event, on rajoute juste une heure.

            if Reservation.objects.filter(
                    user_commande=user,
            ).filter(
                Q(event__datetime__range=(start_this_event, end_this_event)) |
                Q(event__end_datetime__range=(start_this_event, end_this_event)) |
                Q(event__datetime__lte=start_this_event, event__end_datetime__gte=end_this_event)
            ).exists():
                raise serializers.ValidationError(_("Vous avez déjà une réservation sur ce créneau horaire."))

        # Build validated custom_form from dynamic fields (prefixed with 'form__') across selected products
        request = self.context.get('request')
        req_data = request.data if request is not None else self.initial_data
        selected_products = list(products_dict.keys())
        custom_form = build_custom_form_from_request(req_data, selected_products, prefix='form__')

        # On fabrique l'objet reservation
        reservation = Reservation.objects.create(
            user_commande=user,
            event=event,
            custom_form=custom_form or None,
        )

        if options:
            for option in options:
                reservation.options.add(option)

        self.reservation = reservation

        # Fabrication de la reservation et des tickets en fonction du type de produit
        # Source de vente selon le contexte / Sale origin from context
        sale_origin = self.context.get('sale_origin', SaleOrigin.LESPASS)
        # Billet déjà payé ailleurs (ex : caisse LaBoutik) ?
        # Le contexte transporte le flag et le moyen de paiement réel.
        # / Ticket already paid elsewhere (e.g., LaBoutik POS)? Context carries the flag.
        paid_externally = self.context.get('paid_externally', False)
        external_payment_method = self.context.get('external_payment_method', None)
        # Réservation à 0 € : TicketCreator encaisse la vente, sauf si l'appelant écrit
        # encore des lignes après lui (l'API v2 passe False et encaisse elle-même).
        # / 0 € reservation: TicketCreator settles the sale unless the caller still writes lines.
        encaisser_la_vente_gratuite = self.context.get('encaisser_la_vente_gratuite', True)
        self.tickets = TicketCreator(
            reservation=reservation,
            products_dict=products_dict,
            promo_code=self.promo_code if hasattr(self, 'promo_code') else None,
            custom_amounts=self.custom_amounts if hasattr(self, 'custom_amounts') else {},
            sale_origin=sale_origin,
            paid_externally=paid_externally,
            external_payment_method=external_payment_method,
            encaisser_la_vente_gratuite=encaisser_la_vente_gratuite,
        )
        self.reservation = reservation
        # On récupère le lien de paiement fabriqué dans le TicketCreator si besoin :

        self.checkout_link = self.tickets.checkout_link if self.tickets.checkout_link else None

        return attrs


class MembershipValidator(serializers.Serializer):
    """
    Validator reclamé lors de la réclamation d'une adhésion depuis le front Lespass
    """
    acknowledge = serializers.BooleanField()
    # Tarifs en euros seulement : un tarif en points ou en temps se vend a la
    # caisse, jamais en ligne (il serait paye en euros par Stripe).
    # / Euro prices only: a points or time price is POS-only.
    price = serializers.PrimaryKeyRelatedField(
        queryset=Price.objects.filter(
            product__categorie_article=Product.ADHESION,
            asset__isnull=True,
            non_fiduciaire=False,
            archived=False,
        )
    )
    custom_amount = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True, min_value=Decimal('0.00'))
    firstname = serializers.CharField(max_length=200)
    lastname = serializers.CharField(max_length=200)
    email = serializers.EmailField()

    options = serializers.PrimaryKeyRelatedField(queryset=OptionGenerale.objects.all(), many=True,
                                                 allow_null=True, required=False)

    # Opt-in newsletter : non obligatoire. Absent du POST (case masquee ou non cochee)
    # = False. La case n'apparait que si Brevo/Ghost est configure (newsletter_active).
    # / Newsletter opt-in: optional. Absent = False. Shown only if Brevo/Ghost configured.
    newsletter = serializers.BooleanField(required=False, default=False)

    def to_internal_value(self, data):
        """
        Interception des données brutes avant validation.
        Intercept raw data before validation.
        
        S'assure que le champ générique 'custom_amount' contient la bonne valeur 
        extraite du champ spécifique au tarif 'custom_amount_{uuid}'.
        Ensures 'custom_amount' field contains the correct value extracted from
        the rate-specific field 'custom_amount_{uuid}'.
        """
        # On identifie le tarif sélectionné / Identify selected rate
        price_uuid = data.get('price')
        
        if price_uuid:
            # Recherche du montant spécifique / Look for specific amount
            specific_field = f"custom_amount_{price_uuid}"
            raw_val = data.get(specific_field)
            
            # Si une valeur est trouvée, on l'utilise / If value found, use it
            if raw_val not in [None, '', 'null']:
                if not hasattr(data, '_mutable') or not data._mutable:
                    data = data.copy()
                data['custom_amount'] = raw_val

        return super().to_internal_value(data)

    @staticmethod
    def get_checkout_stripe(membership: Membership, sale_origin: str = SaleOrigin.LESPASS):
        # Fiche membre créée, si price payant, on crée le checkout stripe :
        price: Price = membership.price
        user: TibilletUser = membership.user
        tenant: Client = connection.tenant

        # besoin pour le retour webhook classique et renouvellement abonnement : ApiBillet.views.Webhook_stripe.post
        metadata = {
            'tenant': f'{tenant.uuid}',
            'tenant_name': f'{tenant.name}',
            'price_uuid': f"{price.uuid}",
            'product_price_name': f"{membership.price.product.name} {membership.price.name}",
            'membership_uuid': f"{membership.uuid}",
            'user': f"{user.email}",
        }

        amount = dec_to_int(membership.contribution_value)

        # Un paiement Stripe = une vente (R5). Chaque appel ouvre une NOUVELLE vente :
        # le lien de paiement d'une adhésion validée rappelle cette fonction quand la
        # session précédente a expiré, et l'ancienne vente reste EN_ATTENTE, sans numéro.
        # / One Stripe payment = one sale. Each call opens a NEW sale; the expired
        # payment's sale stays PENDING, without number.
        vente = ouvrir_vente(
            origine=sale_origin,
            nature=Vente.Nature.VENTE,
            client=user,
        )
        ligne_article_adhesion = ajouter_article(
            vente,
            pricesold=get_or_create_price_sold(price, custom_amount=membership.contribution_value),
            quantite=1,
            prix_unitaire=amount,
            taux_tva=_taux_tva_de_la_ligne_de_caisse(price.product, PaymentMethod.STRIPE_NOFED),
            membership=membership,
            payment_method=PaymentMethod.STRIPE_NOFED,
            sale_origin=sale_origin,
        )

        # Création de l'objet paiement stripe en base de donnée
        new_paiement_stripe = CreationPaiementStripe(
            user=user,
            liste_ligne_article=[ligne_article_adhesion, ],
            metadata=metadata,
            reservation=None,
            source=Paiement_stripe.FRONT_BILLETTERIE,
            success_url=f"stripe_return/",
            cancel_url=f"stripe_return/",
            absolute_domain=f"https://{tenant.get_primary_domain()}/memberships/",
            vente=vente,
        )

        # Passage du status en UNPAID
        if not new_paiement_stripe.is_valid():
            raise serializers.ValidationError(new_paiement_stripe.errors)

        paiement_stripe: Paiement_stripe = new_paiement_stripe.paiement_stripe_db
        paiement_stripe.lignearticles.all().update(status=LigneArticle.UNPAID)

        # On ajoute le paiement dans l'objet membership
        membership.stripe_paiement.add(paiement_stripe)

        # Retour de l'url vers qui rediriger
        checkout_stripe_url = new_paiement_stripe.checkout_session.url
        return checkout_stripe_url

    def validate(self, attrs):
        """
        Validation finale et création de l'objet Membership.
        Final validation and creation of the Membership object.
        """
        # Identification du tarif / Rate identification
        self.price: Price = attrs['price']

        # Détermination du montant de la contribution / Contribution amount determination
        # Par défaut, on utilise le prix de base / Default to base price
        amount: Decimal = self.price.prix or Decimal('0.00')
        
        # Si c'est un prix libre, on récupère la valeur personnalisée
        # If it's an open price, retrieve the custom value
        if self.price.free_price:
            # Montant saisi. Pas de « or » ici : Decimal("0") est faux en Python, et un montant
            # saisi à 0 doit être comparé au minimum du tarif, pas remplacé par lui. Le prix du
            # tarif ne sert que lorsque aucun montant n'est envoyé.
            # / The typed amount. No `or` here: Decimal("0") is falsy in Python, and a typed 0
            # must be compared to the price minimum, not replaced by it. The price is the
            # fallback only when no amount is sent.
            montant_saisi = attrs.get('custom_amount')
            amount = montant_saisi if montant_saisi is not None else self.price.prix

            # Validation du montant : jamais négatif / Amount must never be negative
            if amount < Decimal('0.00'):
                raise serializers.ValidationError(_('The amount must be a positive number.'))

            # Stripe refuse les montants entre 0,01 € et 0,49 € : seuls 0 € (gratuit) ou au
            # moins 0,50 € sont acceptés, comme pour les billets.
            # / Stripe rejects amounts between €0.01 and €0.49: only 0 or >= €0.50 allowed.
            if Decimal('0') < amount < Decimal('0.50'):
                raise serializers.ValidationError(_('The amount must be 0 (free) or at least €0.50.'))

            # Validation du montant minimum / Minimum amount validation
            # Le minimum d'un tarif à prix libre peut valoir 0 € : on compare TOUJOURS, sans
            # tester « if price.prix » d'abord. Decimal("0") est faux en Python, et sauter la
            # comparaison accepterait un montant négatif.
            # / A free price minimum can be 0 €: always compare, never test `price.prix` first.
            # Decimal("0") is falsy in Python, and skipping the comparison would accept a
            # negative amount.
            if amount < self.price.prix:
                logger.info(f"Open price {amount} below minimum {self.price.prix}")
                raise serializers.ValidationError(_('The amount must be greater than the minimum amount.'))

            # Validation du montant maximum / Maximum amount validation
            if amount > PRIX_VENDU_MAXIMUM:
                raise serializers.ValidationError(_('The amount is too high.'))

        # Création/Récupération de l'utilisateur après validation des champs
        # Create/Retrieve user after field validation (anti-spam)
        self.user = get_or_create_user(attrs['email'])

        # Vérifications des limites par utilisateur / User limit checks
        if self.price.product.max_per_user_reached(user=self.user):
            raise serializers.ValidationError(_('This product is limited in quantity per person.'))

        # La règle de comptage vit dans Price.max_per_user_reached, comme celle du
        # produit juste au-dessus : un seul endroit décide quelles adhésions comptent.
        # / The counting rule lives in Price.max_per_user_reached, like the product one.
        if self.price.max_per_user_reached(user=self.user):
            logger.info(f"Max per user reached for {uuid_court(self.user.pk)} on price {self.price.uuid}")
            raise serializers.ValidationError(_('This product is limited in quantity per person.'))

        # Stock du tarif d'adhésion (adhésions valides, engagées ou en cours de paiement,
        # voir Price.out_of_stock). / Membership price stock.
        if self.price.out_of_stock():
            raise serializers.ValidationError(_("This rate is sold out."))

        # Création de la fiche membre / Membership record creation
        # On autorise plusieurs adhésions (ex: famille) / Multiple memberships allowed
        membership = Membership.objects.create(
            user=self.user,
            price=self.price,
            contribution_value=amount,
            status=Membership.WAITING_PAYMENT,
            first_name=attrs['firstname'],
            last_name=attrs['lastname'],
            # Newsletter en opt-in explicite : True uniquement si la personne coche la case.
            # / Explicit opt-in: True only if the person ticks the box.
            newsletter=attrs.get('newsletter', False),
        )

        # Gestion de la validation manuelle / Manual validation handling
        if self.price.manual_validation:
            logger.info(f"Membership {membership.uuid} requires manual validation")
            membership.status = Membership.ADMIN_WAITING
            # Notification asynchrone / Async notification
            send_membership_pending_admin.delay(str(membership.uuid))
            send_membership_pending_user.delay(str(membership.uuid))

        # Configuration de la récurrence / Recurrence setup
        if self.price.recurring_payment and self.price.iteration:
            membership.max_iteration = self.price.iteration

        # Association des options / Options association
        options = attrs.get('options', [])
        if options:
            membership.option_generale.set(options)

        # Traitement du formulaire dynamique / Dynamic form processing
        request = self.context.get('request')
        req_data = request.data if request else {}
        custom_form = build_custom_form_from_request(req_data, [self.price.product], prefix='form__')
        membership.custom_form = custom_form or None

        membership.save()
        self.membership = membership

        # Initialisation du paiement Stripe si nécessaire
        # Initiate Stripe payment if required
        self.checkout_stripe_url = None
        payment_mode = (self.context.get('payment_mode') or 'STRIPE').upper()
        sale_origin = self.context.get('sale_origin', SaleOrigin.LESPASS)

        # Un montant de 0€ ne passe jamais par Stripe, même si le mode est STRIPE.
        # A zero amount never goes through Stripe, even if mode is STRIPE.
        zero_amount = membership.contribution_value == Decimal('0.00')

        if membership.status == Membership.WAITING_PAYMENT and payment_mode == 'STRIPE' and not zero_amount:
            self.checkout_stripe_url = self.get_checkout_stripe(membership, sale_origin=sale_origin)
        elif membership.status == Membership.WAITING_PAYMENT and (payment_mode == 'FREE' or zero_amount):
            # Paiement gratuit via API / Free payment via API
            membership.status = Membership.ONCE
            membership.payment_method = PaymentMethod.FREE
            now = timezone.now()
            if not membership.first_contribution:
                membership.first_contribution = now
            membership.last_contribution = now
            membership.save(update_fields=["status", "payment_method", "first_contribution", "last_contribution"])
            # Calcul de la deadline a partir de last_contribution et du type d'abonnement
            # / Compute deadline from last_contribution and subscription type
            membership.set_deadline()

            # La ligne de l'adhésion est l'article d'une vente ouverte avec elle (origine
            # = celle de la ligne, client = l'adhérent). Elle est entièrement offerte : à
            # montant non nul (tarif payant pris en mode « FREE » par l'API), la part
            # offerte vaut tout le total et un règlement FREE du même montant est écrit ;
            # à 0, la vente vaut 0, sans règlement.
            # / The membership line is the item of a sale opened with it. Fully offered:
            # non-zero → offered part = total plus a FREE payment; 0 → sale at 0.
            vente_de_l_adhesion = ouvrir_vente(
                origine=sale_origin,
                nature=Vente.Nature.VENTE,
                client=membership.user,
            )
            price_sold = get_or_create_price_sold(self.price, custom_amount=membership.contribution_value)
            line = ajouter_article(
                vente_de_l_adhesion,
                pricesold=price_sold,
                quantite=1,
                prix_unitaire=dec_to_int(membership.contribution_value),
                taux_tva=_taux_tva_de_la_ligne_de_caisse(self.price.product, PaymentMethod.FREE),
                offert_en_totalite=True,
                membership=membership,
                payment_method=PaymentMethod.FREE,
                sale_origin=sale_origin,
                status=LigneArticle.PAID,
                metadata={"source": "api"},
            )
            # Important pour lancer le triggers pre save qui envoie les mails
            line.save(update_fields=["status"])

            # Encaissée EN DERNIER, après le déclencheur de l'adhésion (e-mails,
            # échéance), qui a passé la ligne VALID.
            # / Settled LAST, after the membership trigger that set the line VALID.
            encaisser_vente(vente_de_l_adhesion)

        return attrs


class TenantCreateValidator:
    """
    Conteneur de la chaine de creation de tenant. La staticmethod
    `create_tenant(wc)` est l'API publique : elle prend une
    `WaitingConfiguration` et provisionne un tenant (Client, Domain,
    admin User, Configuration, Fedow API, Product FREERES).

    HISTORIQUE 2026-05-16 : cette classe etait initialement un
    `serializers.Serializer` qui validait le formulaire legacy
    `/tenant/new/` (email + emailConfirmation + name + cgu + dns_choice +
    captcha x+y=answer). La partie validation a ete SUPPRIMEE avec le
    cleanup du flow legacy — la validation se fait maintenant cote
    `onboard.serializers` (chaque step du wizard a son propre serializer).
    On garde le nom de classe `TenantCreateValidator` pour ne pas casser
    `WaitingConfiguration.create_tenant()` (cf. MetaBillet/models.py:314)
    qui delegue ici.

    APPELE PAR :
      - `WaitingConfiguration.create_tenant()` (MetaBillet/models.py)
        → utilisee par `onboard.tasks.create_tenant_from_draft`
        → utilisee par `onboard.admin.WaitingConfigAdmin.create_tenant`
          (action manuelle ROOT).

    / Container for the tenant creation chain. The staticmethod
    `create_tenant(wc)` is the public API: takes a WaitingConfiguration
    and provisions a tenant (Client, Domain, admin user, Configuration,
    Fedow API, FREERES product). The Serializer validation part was
    removed on 2026-05-16 alongside the legacy `/tenant/new/` cleanup —
    validation now lives in `onboard.serializers`. Class name kept to
    avoid breaking `WaitingConfiguration.create_tenant()` which delegates
    here. Cf. `TECH_DOC/SESSIONS/ONBOARD/`.
    """

    @staticmethod
    def create_tenant(waiting_config: WaitingConfiguration):
        name = waiting_config.organisation
        admin_email = waiting_config.email.lower()
        if waiting_config.tenant:
            raise Exception("Tenant already exists. ")

        with schema_context('public'):
            # Double check for unique name to avoid IntegrityError if name was taken since validation
            if Client.objects.filter(name=name).exists():
                raise Exception(f"The name '{name}' is already taken. ")

            # On prend le premier emplacement vide dont le schéma a reçu TOUTES ses
            # migrations. Un emplacement peut être à moitié migré (migration
            # interrompue) ou en cours de migration par `cron_morning` : le donner à
            # un lieu lui livrerait un schéma cassé. `cron_morning` répare les
            # emplacements en retard chaque matin.
            # / Take the first empty slot whose schema has ALL its migrations: a
            # half-migrated slot would give the venue a broken schema.
            emplacements_vides = Client.objects.filter(
                categorie=Client.WAITING_CONFIG,
            ).order_by('created_on', 'pk')
            if not emplacements_vides.exists():
                raise Exception("No waiting tenant. ")

            tenant = None
            for emplacement in emplacements_vides:
                if schema_est_entierement_migre(emplacement.schema_name):
                    tenant = emplacement
                    break
                logger.warning(
                    f"create_tenant : emplacement {emplacement.schema_name} pas entièrement migré, ignoré.")

            if tenant is None:
                raise Exception(
                    "No fully migrated waiting tenant. "
                    "/ Aucun emplacement vide entièrement migré : lancer migrate_schemas "
                    "sur les emplacements WAITING_CONFIG. ")

            # Slug du sous-domaine : on respecte le slug saisi à l'étape
            # « Votre lieu » (éditable, cf. onboard STEP_VENUE), avec repli sur
            # le slug du nom si absent (compat anciens brouillons / autres flux).
            # / Sub-domain slug: honour the slug entered at the "Your venue" step
            # (editable), falling back to the name slug if missing.
            # Suffixe du domaine : le choix de l'utilisateur (etape « Votre lieu »),
            # avec repli sur le 1er suffixe disponible derive de l'environnement
            # (DOMAIN + ADDITIONAL_DOMAINS). Plus de domaine code en dur, plus de
            # forcage DEBUG : en dev, DOMAIN vaut deja 'tibillet.localhost'.
            # / Domain suffix: the user's choice, fallback on the 1st env-derived
            # suffix. No hardcoded domain, no DEBUG override.
            from onboard.services import dns_suffixes_disponibles
            slug = waiting_config.slug or slugify(name)
            dns = waiting_config.dns_choice or dns_suffixes_disponibles()[0]

            tenant.name = name
            tenant.on_trial = False
            tenant.categorie = Client.SALLE_SPECTACLE
            tenant.save()

            Domain.objects.get_or_create(
                domain=f'{slug}.{dns}',
                tenant=tenant,
                is_primary=True
            )

            # Liaison immediate entre WaitingConfiguration et le tenant
            # pour eviter les doublons si le reste de la config echoue
            # (l'utilisateur pourrait re-cliquer sur le lien de confirmation)
            # Immediate link between WaitingConfiguration and tenant
            # to avoid duplicates if the rest of the config fails
            # (user might re-click the confirmation link)
            waiting_config.tenant = tenant
            waiting_config.save()

        with tenant_context(tenant):
            ## Création du premier admin:
            from django.contrib.auth.models import Group
            staff_group, created = Group.objects.get_or_create(name="staff")

            # Sans envoi d'email pour l'instant, on l'envoie quand tout sera bien terminé
            user: TibilletUser = get_or_create_user(admin_email, send_mail=False)
            user.client_admin.add(tenant)
            user.is_staff = True
            user.groups.add(staff_group)
            user.save()

            # Le premier admin reçoit le récap du matin et les rapports. C'est le seul
            # abonné d'office : un admin ajouté plus tard s'inscrit lui-même dans
            # l'admin (« Envoi des rapports »). Ajout par pk : le M2M vise le proxy
            # HumanUser et refuse une instance TibilletUser.
            # / The first admin gets the mails. Added by pk: the M2M targets HumanUser.
            from comptabilite.models import ConfigurationDesRapports
            ConfigurationDesRapports.get_solo().destinataires.add(user.pk)

            from BaseBillet.models import Configuration
            config = Configuration.get_solo()
            config.organisation = name
            config.site_web = waiting_config.site_web
            config.short_description = waiting_config.short_description
            config.slug = slugify(name)
            config.email = user.email

            try:
                rootConf = RootConfiguration.get_solo()
                stripe.api_key = rootConf.get_stripe_api()
                config.stripe_mode_test = rootConf.stripe_mode_test
                info_stripe = stripe.Account.retrieve(waiting_config.id_acc_connect)
                # Un lieu sans site saisit souvent tibillet.org chez Stripe : ce
                # n'est pas son site, on ne le recopie pas.
                # / A venue without a website often types tibillet.org at Stripe.
                from BaseBillet.models import est_un_site_du_projet_tibillet
                site_web_declare_chez_stripe = info_stripe.business_profile.url
                if not est_un_site_du_projet_tibillet(site_web_declare_chez_stripe):
                    config.site_web = site_web_declare_chez_stripe
                config.phone = info_stripe.business_profile.support_phone
                if rootConf.stripe_mode_test:
                    config.stripe_connect_account_test = info_stripe.id
                else:
                    config.stripe_connect_account = info_stripe.id
            except Exception as e:
                logger.info("Stripe non ok")
                pass

            config.save()

            # Liaison / création du lieu coté Fedow :
            # S6 : TOUS les tenants (V1 et V2) ont un place sur le Fedow.
            # Le place V2 sert a accepter l'asset federe (FED) du reseau.
            # / S6: every tenant (V1 and V2) has a Fedow place; the V2 place is
            # used to accept the network's federated asset (FED).
            from fedow_connect.fedow_api import FedowAPI
            from fedow_connect.models import FedowConfig
            FedowAPI()
            if not FedowConfig.get_solo().can_fedow():
                raise Exception('Error on install : can_fedow = False')

            # Envoie du mail de connection et validation
            # get_or_create_user(admin_email, force_mail=True)

            # Création des articles par default :
            activate(config.language)
            if not Product.objects.filter(categorie_article=Product.FREERES).exists():
                freeres, created = Product.objects.get_or_create(
                    name=_("Free booking"),
                    categorie_article=Product.FREERES,
                ) # le post save créera le price 0

            # NB : la page d'accueil par défaut (app pages) n'est PLUS créée ici.
            # Elle est fabriquée en fin de tâche d'onboarding
            # (onboard/tasks.py::create_tenant_from_draft, étape 6ter), une fois
            # l'image (config.img) et la description longue posées, juste avant
            # l'email « espace prêt ». Cela garantit un HERO avec la bonne image
            # et un PARAGRAPHE avec la vraie description.
            # / NB: the default home page is NO LONGER created here. It is built at
            # the end of the onboarding task (create_tenant_from_draft, step 6ter),
            # once the image (config.img) and long description are set, right
            # before the "space ready" email. This guarantees a HERO with the
            # correct image and a PARAGRAPH with the real description.

        waiting_config.tenant = tenant
        waiting_config.created = True
        waiting_config.save()

        return tenant


from uuid import UUID


class QrCodeScanPayNfcValidator(serializers.Serializer):
    """
    Valide la lecture NFC pour le paiement par QR Code.

    Attend un payload JSON de type:
      {
        "tagSerial": "62:fe:16:01",
        "ligne_article_uuid_hex": "c351ccd3a07b477ba1dcc8d5bcae72df"
      }

    Erreurs attendues:
      - La carte n'existe pas
      - le format du tag n'est pas bon
      - Il n'y a pas assez de crédit sur la carte
    """
    tagSerial = serializers.CharField(allow_blank=False)
    ligne_article_uuid_hex = serializers.CharField(allow_blank=False)

    def _normalize_tag(self, value: str) -> str:
        if value is None:
            return ''
        v = value.strip().lower().replace(':', '').replace('-', '')

        # Doit être exactement 8 caractères hexadécimaux (4 octets)
        if not re.match(r'^[0-9A-Fa-f]{8}$', v):
            raise serializers.ValidationError(_("le format du tag NFC n\'est pas bon"))

        return v.upper()

    def validate_tagSerial(self, value: str):
        tag_id = self._normalize_tag(value)
        # stocke pour validate()
        self.tag_id = tag_id

        self.fedowAPI = FedowAPI()
        card_serialized = self.fedowAPI.NFCcard.card_tag_id_retrieve(tag_id)
        if not card_serialized:
            raise serializers.ValidationError(_("La carte n'existe pas"))

        if card_serialized.get('is_wallet_ephemere'):
            raise serializers.ValidationError(
                _("La carte n'est pas liée à un.e utilisateur.ice. Merci de demander à la personne propriétaire de la lier en flashant le qrcode au dos de la carte."))

        wallet = Wallet.objects.get(uuid=card_serialized['wallet_uuid'])
        if not wallet.user:
            raise serializers.ValidationError(
                _("Le portefeuille n'est pas liée à un.e utilisateur.ice. Merci de demander à la personne propriétaire de la lier en flashant le qrcode au dos de la carte."))

        self.wallet = wallet
        return value

    def validate_ligne_article_uuid_hex(self, value: str):
        # Seule une demande de paiement QR encore en attente se paie. On la reconnaît à
        # son ORIGINE (`sale_origin`), posée à la génération du QR code : le moyen de
        # paiement de la ligne n'est pas un repère stable.
        # / Only a pending QR payment request can be paid, recognised by its ORIGIN.
        try:
            la_uuid = UUID(value)
            la = LigneArticle.objects.get(uuid=la_uuid, status=LigneArticle.CREATED,
                                          sale_origin=SaleOrigin.QRCODE_MA)
        except Exception:
            raise serializers.ValidationError(_('Paiement introuvable.'))
        self.ligne_article = la
        return value

    def validate(self, attrs):
        self.user_balance = self.fedowAPI.wallet.get_total_fiducial_and_all_federated_token(self.wallet.user)
        if self.user_balance < self.ligne_article.amount:
            raise serializers.ValidationError(_(f'Solde insuffisant. Il reste {dround(self.user_balance)} sur le portefeuille.'))

        return attrs





# CODE MORT, MIS EN COMMENTAIRE : aucune vue n'utilise ce serializer.
# La creation d'evenement passe par l'assistant /event/wizard/ (WizardEventSerializer,
# plus bas dans ce fichier). A supprimer quand le mainteneur le decide.
# / DEAD CODE, COMMENTED OUT: no view uses this serializer. Events are created through
# the wizard (WizardEventSerializer). Delete when decided.
# class EventQuickCreateSerializer(serializers.Serializer):
#     """Serializer DRF pour la création rapide d'un évènement simple via l'offcanvas HTMX.
#
#     Champs en entrée (POST):
#       - name: str (obligatoire)
#       - datetime_start: str (input type="datetime-local") (obligatoire)
#       - datetime_end: str (optionnel)
#       - short_description: str (optionnel, 250 char max côté modèle)
#       - long_description: str (optionnel, HTML autorisé mais nettoyé comme dans l'admin)
#       - postal_address: pk (optionnel)
#       - tags: str (liste séparée par virgules/point-virgule)
#       - img: InMemoryUploadedFile (optionnel) — doit être passé via request.FILES
#
#     Comportements:
#       - Parse les datetimes comme des dates locales (naïves) et les localise dans le fuseau de Configuration.
#       - Valide que datetime_end >= datetime_start si renseigné.
#       - Nettoie long_description via l'utilitaire d'admin pour éviter les injections JS/HTML.
#       - Crée l'Event publié et rattache les tags (création automatique si nécessaires).
#       - Utilise request.user (contexte) pour remplir created_by.
#     """
#
#     name = serializers.CharField(allow_blank=False, trim_whitespace=True, max_length=200)
#     datetime_start = serializers.CharField(allow_blank=False)
#     datetime_end = serializers.CharField(required=False, allow_blank=True)
#     short_description = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=250)
#     long_description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
#     postal_address = serializers.CharField(required=False, allow_blank=True, allow_null=True)
#     tags = serializers.CharField(required=False, allow_blank=True, allow_null=True)
#     jauge_max = serializers.CharField(required=False, allow_blank=True, allow_null=True)
#     # L'image arrive dans files; on la récupère dans create via self.context
#
#     def _get_tz(self):
#         config = Configuration.get_solo()
#         return config.get_tzinfo()
#
#     def _parse_dt_local(self, raw: Optional[str]):
#         if not raw:
#             return None
#         from datetime import datetime
#         dt = datetime.fromisoformat(raw)
#         # Si naïf, on localise dans le fuseau horaire de la configuration
#         if dt.tzinfo is None:
#             dt = dt.replace(tzinfo=self._get_tz())
#         return dt
#
#     def validate(self, attrs: Dict[str, Any]) -> Dict[str, Any]:
#         errors: Dict[str, List[str]] = {}
#
#         # Datetimes
#         try:
#             dt_start = self._parse_dt_local(attrs.get('datetime_start'))
#         except Exception:
#             errors.setdefault('datetime_start', []).append("Format de date invalide. Veuillez utiliser le sélecteur de date.")
#             dt_start = None
#
#         try:
#             dt_end = self._parse_dt_local(attrs.get('datetime_end')) if attrs.get('datetime_end') else None
#         except Exception:
#             errors.setdefault('datetime_end', []).append("Format de date invalide. Veuillez utiliser le sélecteur de date.")
#             dt_end = None
#
#         if dt_start and dt_end and dt_end < dt_start:
#             errors.setdefault('datetime_end', []).append("La fin doit être postérieure au début.")
#
#         # Adresse
#         postal_address = None
#         addr_pk = attrs.get('postal_address')
#         if addr_pk:
#             try:
#                 postal_address = PostalAddress.objects.get(pk=addr_pk)
#             except PostalAddress.DoesNotExist:
#                 errors.setdefault('postal_address', []).append("Adresse sélectionnée introuvable.")
#
#         # Long description sanitation
#         ld = attrs.get('long_description')
#         attrs['long_description'] = admin_clean_html(ld)
#
#         # Jauge maximale (capacité)
#         raw_jauge = attrs.get('jauge_max')
#         jauge_value: Optional[int] = None
#         if raw_jauge not in (None, ""):
#             try:
#                 jauge_value = int(str(raw_jauge).strip())
#                 if jauge_value < 1:
#                     raise ValueError()
#             except Exception:
#                 errors.setdefault('jauge_max', []).append("Veuillez indiquer un nombre entier positif pour la jauge ou laisser vide.")
#
#         # Si une jauge est renseignée, on exige l'existence d'un produit "réservation gratuite"
#         free_res_product = None
#         if jauge_value is not None:
#             try:
#                 free_res_product = Product.objects.filter(
#                     categorie_article=Product.FREERES,
#                     publish=True,
#                     archive=False,
#                 ).first()
#             except Exception:
#                 free_res_product = None
#
#             if not free_res_product:
#                 errors.setdefault('jauge_max', []).append(
#                     "Aucun produit de réservation gratuite n'a été trouvé. Merci de créer d'abord un produit de réservation gratuite dans l'administration."
#                 )
#
#         # Validation de l'unicité (Nom + Date)
#         # On vérifie si un évènement identique existe déjà pour éviter une erreur serveur (500)
#         # et informer l'utilisateur de manière compréhensible.
#         if dt_start and attrs.get('name'):
#             nom_evenement = attrs.get('name').strip()
#             # On cherche en base s'il y a déjà un évènement avec ce nom et cette date précise
#             doublon_existant = Event.objects.filter(
#                 name=nom_evenement,
#                 datetime=dt_start
#             ).exists()
#
#             if doublon_existant:
#                 message_erreur = _("Un évènement avec ce nom et cette date existe déjà.")
#                 # On ajoute le message d'erreur à la liste des erreurs pour le champ 'name'
#                 errors.setdefault('name', []).append(message_erreur)
#
#         if errors:
#             raise serializers.ValidationError(errors)
#
#         attrs['datetime'] = dt_start
#         attrs['end_datetime'] = dt_end
#         attrs['postal_address_obj'] = postal_address
#         attrs['jauge_value'] = jauge_value
#         attrs['free_res_product'] = free_res_product
#         return attrs
#
#     def create(self, validated_data: Dict[str, Any]) -> Event:
#         request = self.context.get('request')
#         name = validated_data.get('name').strip()
#         short_desc = (validated_data.get('short_description') or '').strip() or None
#         long_desc = validated_data.get('long_description') or None
#         postal_address = validated_data.get('postal_address_obj')  # peut être None -> remplacé au save
#         jauge_value = validated_data.get('jauge_value')
#         free_res_product: Optional[Product] = validated_data.get('free_res_product')
#
#         event = Event(
#             name=name,
#             datetime=validated_data['datetime'],
#             end_datetime=validated_data.get('end_datetime') or None,
#             short_description=short_desc,
#             long_description=long_desc,
#             postal_address=postal_address,
#             created_by=(request.user if request and getattr(request, 'user', None) and request.user.is_authenticated else None),
#             published=True,
#         )
#
#         # Image (si transmise)
#         if request and hasattr(request, 'FILES') and request.FILES.get('img'):
#             event.img = request.FILES['img']
#
#         # Capacité / jauge: si fournie, on l'applique et on affiche la jauge
#         if jauge_value is not None:
#             event.jauge_max = jauge_value
#             event.show_gauge = True
#
#         event.save()
#
#         # Tags
#         tags_input = self.initial_data.get('tags') if hasattr(self, 'initial_data') else None
#         if tags_input:
#             names = [t.strip() for t in re.split(r",|;", str(tags_input)) if t and t.strip()]
#             for tname in names:
#                 # Ne pas utiliser "_" pour éviter d'écraser _() de traduction
#                 tag_obj, created = Tag.objects.get_or_create(name=tname)
#                 event.tag.add(tag_obj)
#
#         # Si jauge -> rattacher le produit de réservation gratuite à l'évènement
#         if jauge_value is not None and free_res_product:
#             event.products.add(free_res_product)
#
#         return event


class NumeroDeCarteSerializer(serializers.Serializer):
    """
    Le numéro de carte tapé sur la fiche d'une personne, dans l'admin.
    / The card number typed on a person's admin page.

    LOCALISATION : BaseBillet/validators.py
    Utilisé par : BaseBillet/views.py, MyAccount.admin_verifier_une_carte et
    MyAccount.admin_lier_une_carte.

    Le format (8 hexadécimaux) est contrôlé par `verifier_la_carte_a_lier`
    (QrcodeCashless/services.py), commun avec le formulaire d'adhésion.
    / The format is checked by the shared service.
    """
    numero_de_carte = serializers.CharField(
        max_length=20,
        error_messages={
            "required": _("Entrez le numéro imprimé sur la carte."),
            "blank": _("Entrez le numéro imprimé sur la carte."),
            "max_length": _("Le numéro de carte doit avoir 8 caractères : des chiffres et des lettres de A à F."),
        },
    )


class PaiementHorsLigneSerializer(serializers.Serializer):
    """
    Valide les données d'un paiement hors-ligne (espèces, chèque, virement).
    / Validates offline payment data (cash, check, transfer).

    LOCALISATION : BaseBillet/validators.py
    """
    amount = serializers.DecimalField(max_digits=10, decimal_places=2)
    payment_method = serializers.ChoiceField(choices=PaymentMethod.classic())

    def validate_amount(self, valeur_montant):
        # Le montant doit être positif
        # / Amount must be positive
        if valeur_montant <= 0:
            raise serializers.ValidationError(_("Le montant doit être positif."))
        return valeur_montant

    def validate(self, donnees_validees):
        # FREE avec montant > 0 est interdit
        # / FREE with amount > 0 is forbidden
        montant = donnees_validees.get('amount')
        moyen = donnees_validees.get('payment_method')
        if moyen == PaymentMethod.FREE and montant and montant > 0:
            raise serializers.ValidationError(
                _("Impossible d'utiliser 'Offert' avec un montant positif.")
            )
        return donnees_validees


# ---------------------------------------------------------------------------
# Wizard event admin (S3 EVENT_WIZARD)
# / Admin event wizard serializers (S3 EVENT_WIZARD)
# ---------------------------------------------------------------------------

class WizardPlaceSelectSerializer(serializers.Serializer):
    """
    Page 1 du choix de lieu (wizards event admin + public).
    L'utilisateur choisit SOIT une adresse existante (via une liste
    filtrable), SOIT la creation d'un nouveau lieu en saisissant juste
    son nom. La carte (coordonnees GPS + adresse postale) arrive en page 2.
    / Step 1 of the place selection (admin + public event wizards).
    The user picks EITHER an existing address (filterable list) OR creates
    a new place by entering just its name. The map (GPS + postal address)
    comes on page 2.
    """

    # Cas "adresse existante" : pk d'une PostalAddress.
    # / "Existing address" case: pk of a PostalAddress.
    postal_address = serializers.CharField(required=False, allow_blank=True)

    # Cas "nouveau lieu" : seulement le nom (la carte vient en page 2).
    # / "New place" case: only the name (the map comes on page 2).
    new_address_name = serializers.CharField(
        required=False, allow_blank=True, max_length=200,
    )

    # Email du proposeur. Obligatoire SEULEMENT pour un visiteur anonyme :
    # un connecte a deja un compte. EmailField valide le FORMAT ; l'obligation
    # (anonyme) est verifiee dans validate() via le contexte request.
    # / Proposer email. Required ONLY for anonymous visitors (a logged-in user
    # already has an account). EmailField validates the FORMAT; the requirement
    # for anonymous visitors is checked in validate() using the request context.
    email_proposeur = serializers.EmailField(required=False, allow_blank=True)

    def validate(self, attrs):
        # Email du proposeur : obligatoire pour un visiteur anonyme. On le
        # verifie en premier pour afficher l'erreur des le premier POST.
        # / Proposer email: required for anonymous visitors. Checked first so
        # the error shows on the very first POST.
        request = self.context.get("request")
        if request is not None and not request.user.is_authenticated:
            email_value = (attrs.get("email_proposeur") or "").strip()
            if not email_value:
                raise serializers.ValidationError({
                    "email_proposeur": _(
                        "Merci d'indiquer votre adresse e-mail pour proposer un évènement."
                    ),
                })

        # On determine le mode selon ce qui est soumis : un pk d'adresse
        # existante OU un nom de nouveau lieu. Le JS du toggle desactive les
        # champs du bloc cache, donc un seul des deux arrive ici.
        # / Mode is decided by what is submitted: an existing pk OR a new name.
        # The toggle JS disables hidden-block inputs, so only one arrives.
        pk_value = (attrs.get("postal_address") or "").strip()
        nom_value = (attrs.get("new_address_name") or "").strip()

        if pk_value:
            if not PostalAddress.objects.filter(pk=pk_value).exists():
                raise serializers.ValidationError({
                    "postal_address": _("Adresse sélectionnée introuvable."),
                })
            attrs["_mode"] = "existing"
            attrs["postal_address"] = pk_value
            return attrs

        if nom_value:
            attrs["_mode"] = "new"
            attrs["new_address_name"] = nom_value
            return attrs

        # Ni adresse existante ni nom de nouveau lieu : on bloque.
        # / Neither an existing address nor a new place name: block.
        raise serializers.ValidationError({
            "postal_address": _(
                "Choisissez une adresse existante ou saisissez le nom "
                "d'un nouveau lieu."
            ),
        })


class WizardPlaceMapSerializer(serializers.Serializer):
    """
    Page 2 du choix de lieu (creation d'un nouveau lieu).
    Le nom du lieu est deja en session (saisi en page 1) ; ici on valide la
    position issue de la carte (lat/lng obligatoires) et les champs adresse
    auto-remplis par le geocodage inverse.
    / Step 2 of the place selection (new place creation). The place name is
    already in session (entered on page 1); here we validate the map position
    (lat/lng required) and the address fields auto-filled by reverse geocoding.
    """

    street_address = serializers.CharField(
        required=False, allow_blank=True, max_length=255,
    )
    postal_code = serializers.CharField(
        required=False, allow_blank=True, max_length=20,
    )
    address_locality = serializers.CharField(
        required=False, allow_blank=True, max_length=120,
    )
    address_country = serializers.CharField(
        required=False, allow_blank=True, max_length=80, default="France",
    )
    # Champs prefixes par le widget carte / Fields prefixed by the map widget
    place_latitude = serializers.FloatField(
        required=False, min_value=-90, max_value=90, allow_null=True,
    )
    place_longitude = serializers.FloatField(
        required=False, min_value=-180, max_value=180, allow_null=True,
    )
    place_adresse = serializers.CharField(
        required=False, allow_blank=True, max_length=500,
    )

    def validate(self, attrs):
        # La carte fait foi pour la position : lat/lng obligatoires.
        # L'adresse postale (rue, CP, ville) est auto-remplie mais requise
        # pour creer une PostalAddress exploitable.
        # / The map is the source of truth for the position: lat/lng required.
        # The postal address is auto-filled but required to create a usable
        # PostalAddress.
        manquants = []
        for champ in ("street_address", "postal_code", "address_locality"):
            if not (attrs.get(champ) or "").strip():
                manquants.append(champ)
        if attrs.get("place_latitude") is None:
            manquants.append("place_latitude")
        if attrs.get("place_longitude") is None:
            manquants.append("place_longitude")

        if manquants:
            erreurs = {champ: [_("Ce champ est obligatoire.")] for champ in manquants}
            raise serializers.ValidationError(erreurs)

        return attrs


class WizardEventSerializer(serializers.Serializer):
    """
    Serializer unifie du wizard event (front, CHANTIER-03). Champs communs + tags
    + jauge_max (commun a tous : staff comme proposeurs). Pas de garde "module"
    ici (elle vit dans EventWizard._garde_acces).
    / Unified event wizard serializer. Common fields + tags + jauge_max (shared by
    everyone, staff and proposers). Module guard lives in the ViewSet.

    LOCALISATION : BaseBillet/validators.py
    """
    name = serializers.CharField(max_length=200)
    datetime = serializers.DateTimeField()
    long_description = serializers.CharField(
        required=False, allow_blank=True, max_length=5000,
    )
    image = serializers.ImageField(required=False, allow_null=True)
    tags = serializers.CharField(required=False, allow_blank=True)
    # max_value : voir Event.JAUGE_MAXIMALE_POSSIBLE (limite de la base).
    # / max_value: see Event.JAUGE_MAXIMALE_POSSIBLE (DB limit).
    jauge_max = serializers.IntegerField(
        required=False, allow_null=True, min_value=1,
        max_value=Event.JAUGE_MAXIMALE_POSSIBLE,
        error_messages={
            "max_value": _("La jauge ne peut pas dépasser {max_value} places."),
        },
    )
    # Comptes à mentionner sur les réseaux sociaux (facultatifs). Le formulaire ne
    # les affiche que si le module « Réseaux sociaux » est allumé. Même longueur que
    # PreparationCommunication.mentions_* (reseaux_sociaux/models.py).
    # / Accounts to mention (optional), shown only with the social networks module on.
    mentions_instagram = serializers.CharField(
        required=False, allow_blank=True, max_length=500,
    )
    mentions_mastodon = serializers.CharField(
        required=False, allow_blank=True, max_length=500,
    )

    def validate_tags(self, value):
        """
        Verifie la longueur de chaque tag. Un tag fait au plus 50 caracteres
        (Tag.name, max_length=50). Sans ce controle, la creation de l'evenement
        plante en base a la finalisation.
        Le decoupage (virgule ou point-virgule) est le meme que dans
        _creer_event_depuis_brouillon (BaseBillet/views.py).
        / Checks each tag length (Tag.name max 50 chars). Same split as the creation.
        """
        longueur_max_d_un_tag = Tag._meta.get_field("name").max_length
        noms_tags = [t.strip() for t in re.split(r"[,;]", value or "") if t.strip()]
        for nom_tag in noms_tags:
            if len(nom_tag) > longueur_max_d_un_tag:
                raise serializers.ValidationError(
                    _("Un tag fait au plus %(max)s caractères. Séparez les tags par des virgules.")
                    % {"max": longueur_max_d_un_tag}
                )
        return value
