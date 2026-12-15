from django.utils.translation import gettext_lazy as _
from import_export import resources, fields
from import_export.fields import Field
from django import forms

from Administration.importers.reponses_formulaire_export import cles_des_reponses_a_exporter
from BaseBillet.models import Ticket, Event, Configuration
from unfold.contrib.import_export.forms import ExportForm


class JSONKeyField(Field):
    """A Field that exports a value from Reservation.custom_form for a given key."""
    def __init__(self, key: str, column_name: str = None):
        # attribute isn't used for value extraction; keep None
        super().__init__(column_name=column_name or key)
        self.key = key

    def get_value(self, obj):
        # obj is a Ticket; fetch parent reservation.custom_form
        reservation = getattr(obj, 'reservation', None)
        data = getattr(reservation, 'custom_form', None) if reservation else None
        if isinstance(data, dict):
            import json as _json
            value = data.get(self.key)
            # Apply safe_join-like behavior for CSV readability
            if isinstance(value, list):
                return ", ".join(map(str, value))
            if isinstance(value, bool):
                return _("Yes") if value else _("No")
            if isinstance(value, dict):
                return _json.dumps(value, ensure_ascii=False)
            return value
        return None


class TicketExportResource(resources.ModelResource):
    # Define fields from related models
    event_name = Field(attribute='reservation__event__name', column_name='event_name')
    event_datetime = Field(column_name='event_datetime')
    # first_name = Field(attribute='first_name', column_name='first_name')
    # last_name = Field(attribute='last_name', column_name='last_name')
    status_display = Field(attribute='get_status_display', column_name='status')
    price_name = Field(attribute='pricesold__price__name', column_name='price_name')
    product_name = Field(attribute='pricesold__productsold__product__name', column_name='product_name')
    options = Field(attribute='options', column_name='options')
    reservation_datetime = Field(column_name='reservation_datetime')
    # Le moyen de paiement est lu sur le billet, sinon sur sa ligne de vente
    # (billet vendu en ligne) : voir dehydrate_payment_method_display.
    # / Read on the ticket, else on its sale line (online ticket).
    payment_method_display = Field(column_name='payment_method')

    # Prix payé (après remise) et code promo du billet : ils permettent de compter
    # les billets payés et les billets offerts par un code.
    # / Price paid (after discount) and promo code: count paid vs offered tickets.
    price_paid = Field(column_name='price_paid')
    promotional_code = Field(column_name='promotional_code')

    # Ticket fields
    numero_uuid = Field(attribute='numero_uuid', column_name='numero_uuid')

    # Champs d'identification de la personne et de la reservation
    # / Person and reservation identification fields
    email = Field(attribute='reservation__user_commande__email', column_name='email')
    user_id = Field(column_name='userId')
    reservation_uuid = Field(attribute='reservation__uuid', column_name='reservation_uuid')


    # --- Dynamic columns for Reservation.custom_form ---
    def before_export(self, queryset, *args, **kwargs):
        """
        Prépare les colonnes des réponses au formulaire personnalisé.
        / Prepares the custom form answer columns.

        On lit les clés des réponses des billets exportés, et les produits de ces
        billets. cles_des_reponses_a_exporter (reponses_formulaire_export.py) trie
        les colonnes dans l'ordre d'affichage des questions. Issue #290.
        / Keys and products of the exported tickets; ordering is done by
        cles_des_reponses_a_exporter.
        """
        keys = set()
        uuids_des_produits = set()
        try:
            for obj in queryset:
                reservation = getattr(obj, 'reservation', None)
                data = getattr(reservation, 'custom_form', None) if reservation else None
                if isinstance(data, dict):
                    for k in data.keys():
                        if k is not None:
                            keys.add(str(k))
        except Exception:
            pass

        # Les produits des billets, en UNE requête (pas une par billet).
        # / The tickets' products, in ONE query.
        if hasattr(queryset, 'values_list'):
            for uuid_du_produit in queryset.values_list('pricesold__productsold__product_id', flat=True).distinct():
                if uuid_du_produit is not None:
                    uuids_des_produits.add(uuid_du_produit)
        self._custom_form_keys = cles_des_reponses_a_exporter(keys, uuids_des_produits)

    def get_export_fields(self, *args, **kwargs):
        base_fields = super().get_export_fields(*args, **kwargs)
        # Avoid duplicates by column name
        existing = set()
        for f in base_fields:
            name = getattr(f, 'column_name', None) or getattr(f, 'attribute', None)
            if name:
                existing.add(str(name))
        dynamic_fields = []
        for key in getattr(self, '_custom_form_keys', []):
            if key not in existing:
                dynamic_fields.append(JSONKeyField(key=key, column_name=key))
        return base_fields + dynamic_fields

    def get_export_headers(self, selected_fields=None, *args, **kwargs):
        # Build headers directly from field column names to support dynamic fields
        fields = selected_fields or self.get_export_fields(*args, **kwargs)
        return [f.column_name for f in fields]

    def get_field_name(self, field):
        # Gracefully handle dynamically generated JSONKeyField instances
        if isinstance(field, JSONKeyField):
            return field.column_name
        return super().get_field_name(field)


    def dehydrate_user_id(self, ticket):
        """
        Format user_id as "email uuid[:4]"
        """
        if ticket.reservation and ticket.reservation.user_commande:
            email = ticket.reservation.user_commande.email
            uuid_prefix = str(ticket.reservation.uuid)[:4]
            return f"{email} {uuid_prefix}"
        return ""

    class Meta:
        model = Ticket
        fields = (
            'event_name',
            'event_datetime',
            'email',
            'user_id',
            'reservation_uuid',
            'numero_uuid',
            # 'first_name',
            # 'last_name',
            'status_display',
            'price_name',
            'product_name',
            'options',
            'reservation_datetime',
            'payment_method_display',
            'price_paid',
            'promotional_code',
        )
        export_order = ('event_name', 'event_datetime', 'first_name', 'last_name', 'email', 'user_id', 'reservation_uuid', 'numero_uuid')

    def dehydrate_event_datetime(self, ticket):
        """
        Format event_datetime in a human-readable format with the venue's timezone.
        """
        if ticket.reservation and ticket.reservation.event and ticket.reservation.event.datetime:
            tzlocal = Configuration.get_solo().get_tzinfo()
            localized_datetime = ticket.reservation.event.datetime.astimezone(tzlocal)
            return localized_datetime.strftime('%d/%m/%Y %H:%M')
        return ""

    def dehydrate_payment_method_display(self, ticket):
        return ticket.moyen_de_paiement()

    def dehydrate_price_paid(self, ticket):
        # Le prix du tarif vendu est déjà le prix après remise (code promo, prix libre).
        # / The sold price is already the price after discount (promo code, free price).
        return ticket.paid()

    def dehydrate_promotional_code(self, ticket):
        code_promo = ticket.code_promo()
        if code_promo is None:
            return ""
        return code_promo.name

    def dehydrate_reservation_datetime(self, ticket):
        """
        Format reservation_datetime in a human-readable format with the venue's timezone.
        """
        if ticket.reservation and ticket.reservation.datetime:
            tzlocal = Configuration.get_solo().get_tzinfo()
            localized_datetime = ticket.reservation.datetime.astimezone(tzlocal)
            return localized_datetime.strftime('%d/%m/%Y %H:%M')
        return ""

    def filter_queryset(self, queryset, request=None):
        # Filter queryset based on the selected event
        event_id = None

        # Try to get event_id from different possible sources
        if request:
            # Check if event_id is in POST data
            if hasattr(request, 'POST') and request.POST.get('event'):
                event_id = request.POST.get('event')
            # Check if event_id is in GET data
            elif hasattr(request, 'GET') and request.GET.get('event'):
                event_id = request.GET.get('event')
            # Check if event_id is directly attached to the request
            elif hasattr(request, 'event'):
                event_id = request.event
            # Check if there's a form_data attribute
            elif hasattr(request, 'form_data') and request.form_data.get('event'):
                event_id = request.form_data.get('event')

            # Check if status_valid=Y is in the URL
            status_valid = None
            if hasattr(request, 'GET') and request.GET.get('status_valid'):
                status_valid = request.GET.get('status_valid')

        if event_id:
            queryset = queryset.filter(reservation__event_id=event_id)

        # Filter by valid status if status_valid=Y is in the URL
        if request and hasattr(request, 'GET') and request.GET.get('status_valid') == 'Y':
            queryset = queryset.filter(status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED])

        return queryset


# class TicketExportForm(ExportForm):
#     event = forms.ModelChoiceField(
#         queryset=Event.objects.all(),
#         required=False,
#         label=_("Event"),
#         help_text=_("Select an event to filter tickets")
#     )
