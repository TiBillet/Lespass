"""
Enregistrements de l'administration Django pour le module booking.
/ Django admin registrations for the booking module.

LOCALISATION : booking/admin.py
"""
import json

from django.contrib import admin, messages
from django.db import connection, models
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.forms import ModelForm
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django import forms
# ModelAdmin vient de Administration/admin/base.py : c'est le ModelAdmin
# d'Unfold plus le placeholder de recherche tire de search_fields.
# / Project ModelAdmin: Unfold's, plus the search placeholder.
from Administration.admin.base import ModelAdmin
from unfold.admin import TabularInline
from unfold.contrib.filters.admin import ChoicesDropdownFilter
from unfold.widgets import UnfoldAdminSelect2Widget, UnfoldAdminDateWidget, UnfoldAdminSplitDateTimeWidget
from django.utils.translation import gettext_lazy as _
from unfold.widgets import (
    UnfoldAdminEmailInputWidget,
    UnfoldAdminSelectWidget,
    UnfoldAdminSelect2Widget,
    UnfoldAdminTextInputWidget,
)
from import_export.admin import ExportActionModelAdmin
from unfold.contrib.import_export.forms import ExportForm
from unfold.contrib.forms.widgets import WysiwygWidget
from Administration.admin.mixins import ExportCsvLisibleParExcelMixin, ExportToutSelectionnerParLesFiltresMixin, FondParJourMixin
from Administration.importers.resources_bookings_exporters import BookingExportResource
from Administration.admin.site import staff_admin_site, sanitize_textfields
# L'onglet « Badges » des fiches (app openbadge).
# / The "Badges" tab of the change pages (openbadge app).
from Administration.admin.openbadge import BadgesDeLaRessourceInline, inlines_avec_l_onglet_badges
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from AuthBillet.models import TibilletUser
from AuthBillet.utils import get_or_create_user
from BaseBillet.models import Event, PaymentMethod, Price, Product
from booking.booking_engine import (
    Interval,
    creer_booking_par_admin,
    get_existing_bookings_for_resource,
    verifier_que_l_admin_peut_poser_sur,
)
from booking.models import (
    Booking,
    Calendar,
    ClosedPeriod,
    OpeningEntry,
    Resource,
    ResourceGroup,
    WeeklyOpening,
)


class ClosedPeriodInline(TabularInline):
    model = ClosedPeriod
    extra = 0
    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)



class OpeningEntryInline(TabularInline):
    model = OpeningEntry
    extra = 0
    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)



@admin.register(Calendar, site=staff_admin_site)
class CalendarAdmin(ModelAdmin):
    inlines = [ClosedPeriodInline]


    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)



@admin.register(WeeklyOpening, site=staff_admin_site)
class WeeklyOpeningAdmin(ModelAdmin):
    inlines = [OpeningEntryInline]

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class BookingAddForm(ModelForm):
    """
    Formulaire d'ajout d'une réservation par un administrateur.
    / Form for an admin to add a booking.

    LOCALISATION : Administration/admin/resources.py

    Deux usages :
    - « Réservation » : une personne présente sur place demande une ressource. Elle paie
      sur place (espèces, CB, chèque…), sans passer par Stripe.
    - « Blocage » : la ressource est indisponible (réparation, travaux). Aucune vente.
    Dans les deux cas, l'administrateur choisit librement le début et la fin : le
    planning hebdomadaire et les fermetures ne s'appliquent pas à lui.
    / Two uses: a booking for a person on site (paid on site), or a block. The weekly
    schedule and closures do not apply to the admin.
    """

    KIND_BOOKING = "booking"
    KIND_BLOCK = "block"

    kind = forms.ChoiceField(
        required=True,
        choices=[
            (KIND_BOOKING, _("Réservation pour une personne")),
            (KIND_BLOCK, _("Blocage de la ressource (réparation, travaux…)")),
        ],
        initial=KIND_BOOKING,
        widget=UnfoldAdminSelectWidget(),
        label=_("Type"),
    )
    resource = forms.ModelChoiceField(
        required=True,
        queryset=Resource.objects.none(),
        widget=UnfoldAdminSelectWidget(),
        label=_("Resource"),
    )
    start = forms.SplitDateTimeField(
        required=True,
        widget=UnfoldAdminSplitDateTimeWidget(),
        label=_("Début"),
    )
    end = forms.SplitDateTimeField(
        required=True,
        widget=UnfoldAdminSplitDateTimeWidget(),
        label=_("Fin"),
    )
    reason = forms.CharField(
        required=False,
        max_length=250,
        widget=UnfoldAdminTextInputWidget(),
        label=_("Motif du blocage"),
        help_text=_("Pour un blocage seulement. Exemple : réparation de la machine."),
    )
    email = forms.EmailField(
        required=False,
        widget=UnfoldAdminEmailInputWidget(),
        label=_("Email"),
        help_text=_("Pour une réservation. Le compte est créé s'il n'existe pas, sans mail de validation."),
    )
    price = forms.ChoiceField(
        required=False,
        # Select simple : le JS cache les tarifs des autres ressources (Select2 ne le permet pas).
        # / Plain select: the JS hides other resources' rates (Select2 would not allow it).
        widget=UnfoldAdminSelectWidget(),
        label=_("Rate"),
        help_text=_("Pour une réservation. Le tarif doit être celui de la ressource choisie."),
    )
    payment_method = forms.ChoiceField(
        required=False,
        choices=[("", _("Sélectionner un moyen de paiement"))] + PaymentMethod.classic(),
        widget=UnfoldAdminSelectWidget(),
        label=_("Payment method"),
    )
    amount = forms.DecimalField(
        required=False,
        min_value=0,
        decimal_places=2,
        widget=UnfoldAdminTextInputWidget(attrs={"type": "number", "step": "0.01", "min": "0"}),
        label=_("Montant total payé"),
        help_text=_("Laissez vide pour le prix du tarif × la durée. Obligatoire pour un prix libre."),
    )

    class Meta:
        model = Booking
        fields = []

    class Media:
        # Cache les tarifs qui ne sont pas ceux de la ressource choisie.
        # / Hides the rates that do not belong to the chosen resource.
        js = ("admin/js/booking_price_by_resource.js",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ressources = Resource.objects.all().order_by("name")
        self.fields["resource"].queryset = ressources

        # Pour le JS : quel produit pour chaque ressource, et pour chaque tarif.
        # / For the JS: which product for each resource, and for each rate.
        produit_de_chaque_ressource = {}
        for ressource in ressources:
            produit_de_chaque_ressource[str(ressource.pk)] = str(ressource.product_id)
        self.fields["resource"].widget.attrs["data-product-of-resource"] = json.dumps(
            produit_de_chaque_ressource
        )
        produit_de_chaque_tarif = {}

        # Un choix par tarif de produit « ressource » non archivé.
        # / One choice per non-archived price of a resource product.
        choix_des_tarifs = [("", _("Choisir un tarif"))]
        tarifs = Price.objects.filter(
            product__categorie_article=Product.RESOURCE, archived=False,
        ).select_related("product").order_by("product__name", "name")
        for tarif in tarifs:
            libelle = f"{tarif.product.name} - {tarif.name} - {tarif.prix}€/h"
            choix_des_tarifs.append((str(tarif.pk), libelle))
            produit_de_chaque_tarif[str(tarif.pk)] = str(tarif.product_id)
        self.fields["price"].choices = choix_des_tarifs
        self.fields["price"].widget.attrs["data-product-of-price"] = json.dumps(
            produit_de_chaque_tarif
        )

    def clean(self):
        cleaned_data = super().clean()
        if self.errors:
            return cleaned_data

        est_un_blocage = cleaned_data["kind"] == self.KIND_BLOCK
        resource = cleaned_data["resource"]
        # Début et fin sont déjà à l'heure du lieu : Customers/views.py
        # (TimezoneMiddleware) active le fuseau du lieu pour lire les formulaires.
        # / Start and end are already in venue time (TimezoneMiddleware).
        debut = cleaned_data["start"]
        fin = cleaned_data["end"]

        if not est_un_blocage:
            # Une réservation demande la personne, le tarif et le moyen de paiement.
            # / A booking needs the person, the rate and the payment method.
            for nom_du_champ in ("email", "price", "payment_method"):
                if not cleaned_data.get(nom_du_champ):
                    self.add_error(nom_du_champ, _("Obligatoire pour une réservation."))
            if self.errors:
                return cleaned_data

            # INDISPENSABLE : get_or_create_user (appelé par save) rend None pour une
            # adresse marquée en erreur (un ancien mail n'a pas été distribué). Sans
            # ce contrôle, la réservation partirait sans personne et la page planterait.
            # / get_or_create_user returns None for an address flagged as failing:
            # refuse it here, or save() would crash.
            email_en_minuscules = cleaned_data["email"].lower()
            adresse_marquee_en_erreur = TibilletUser.objects.filter(
                email=email_en_minuscules, email_error=True,
            ).exists()
            if adresse_marquee_en_erreur:
                self.add_error("email", _(
                    "Cette adresse est marquée en erreur : un ancien mail n'a pas été "
                    "distribué. Corrigez-la sur la fiche de l'utilisateur."
                ))
                return cleaned_data

            tarif = Price.objects.filter(pk=cleaned_data["price"]).select_related("product").first()
            if tarif is None or tarif.product_id != resource.product_id:
                self.add_error("price", _("Ce tarif n'appartient pas à cette ressource."))
                return cleaned_data
            if tarif.free_price and cleaned_data.get("amount") is None:
                self.add_error("amount", _("Indiquez le montant pour un tarif à prix libre."))
                return cleaned_data
            cleaned_data["tarif"] = tarif

        refus = verifier_que_l_admin_peut_poser_sur(resource, debut, fin, est_un_blocage)
        if refus is not None:
            raise forms.ValidationError(refus)
        return cleaned_data

    def save(self, commit=True):
        """
        Crée la réservation par le moteur. L'admin Django rappelle ensuite obj.save() sur
        ce que l'on renvoie : sans effet, le booking est déjà complet.
        / Creates the booking via the engine. Django admin then calls obj.save() on it:
        harmless.

        INDISPENSABLE : self.administrateur est posé par BookingAdmin.get_form, sur la
        classe du formulaire, à chaque requête. Hors de l'admin, ce formulaire ne marche
        pas : la ligne « administrateur=self.administrateur » lève AttributeError.
        / self.administrateur is set by BookingAdmin.get_form on each request. Outside
        the admin, this form raises AttributeError.
        """
        donnees = self.cleaned_data
        est_un_blocage = donnees["kind"] == self.KIND_BLOCK

        membre = None
        if not est_un_blocage:
            membre = get_or_create_user(donnees["email"], send_mail=False)

        booking = creer_booking_par_admin(
            resource=donnees["resource"],
            start_datetime=donnees["start"],
            end_datetime=donnees["end"],
            administrateur=self.administrateur,
            bloquer=est_un_blocage,
            motif=donnees.get("reason") or "",
            member=membre,
            price=donnees.get("tarif"),
            payment_method=donnees.get("payment_method"),
            montant_total=donnees.get("amount"),
        )
        self.instance = booking
        # L'admin Django appelle save_m2m après save(commit=False) : rien à enregistrer.
        # / Django admin calls save_m2m after save(commit=False): nothing to save.
        self.save_m2m = self._rien_a_enregistrer
        return booking

    def _rien_a_enregistrer(self):
        return None


@admin.register(Booking, site=staff_admin_site)
class BookingAdmin(FondParJourMixin, ExportCsvLisibleParExcelMixin, ExportToutSelectionnerParLesFiltresMixin, ModelAdmin, ExportActionModelAdmin):

    # Triée par créneau, le plus lointain en haut : les créneaux passés restent en bas.
    # Les réservations du même jour ont le même fond.
    # / Sorted by slot, furthest first, past slots at the bottom; same day, same background.
    ordering = ("-start_datetime",)
    champ_du_jour = "start_datetime"

    # custom_form est retiré du formulaire : pas d'édition du JSON brut.
    # Les réponses s'affichent en tableau sous la fiche (change_form_after_template).
    # / custom_form is not editable as raw JSON; shown as a table below the form.
    exclude = ["commande", "custom_form"]
    change_form_after_template = "admin/booking/custom_form.html"

    list_display = (
        'booked_at',
        'user',
        'resource',
        'creneau_reserve',
        'status',
        'duree_totale',
        'montant_paye',
    )

    # Le jour et les heures du créneau, à l'heure du lieu. Un clic sur l'en-tête
    # trie par début de créneau.
    # / Slot day and times, in venue time. The header sorts by slot start.
    @admin.display(description=_("Créneau"), ordering="start_datetime")
    def creneau_reserve(self, obj):
        # fond_du_jour est posé par FondParJourMixin, seulement si la liste est triée par créneau.
        # / Set by FondParJourMixin, only when the list is sorted by slot.
        return format_html(
            '<span data-fond-du-jour="{}">{}</span>',
            getattr(obj, "fond_du_jour", ""),
            self._horaire_lisible(obj.start_datetime, obj.end_datetime),
        )

    # Libellés français des deux colonnes calculées : les méthodes du modèle
    # (Booking.total_time, Booking.total_paid) n'en ont pas.
    # / French headers for the two computed columns: the model methods have none.
    @admin.display(description=_("Durée totale"))
    def duree_totale(self, obj):
        return obj.total_time()

    @admin.display(description=_("Montant payé"))
    def montant_paye(self, obj):
        return obj.total_paid()


    # search_fields = ['event__name', 'user_commande__email', 'datetime', 'custom_form']
    # Filtre en liste déroulante (Unfold), envoyé par le bouton « Filtrer ».
    # / Dropdown filter (Unfold), sent by the "Filter" button.
    list_filter = [
        ('status', ChoicesDropdownFilter),
        'start_datetime'
    ]

    # Export lisible : date, heure de début et de fin à l'heure du lieu, statut en libellé.
    # / Readable export: date, start and end time in venue time, status as a label.
    resource_classes = [BookingExportResource]
    export_form_class = ExportForm

    def get_export_queryset(self, request):
        # La ressource et l'utilisateur sont lus à chaque ligne exportée :
        # on les charge en une seule requête.
        # / Resource and user are read on every exported row: load them in one query.
        queryset_de_l_export = super().get_export_queryset(request)
        queryset_de_l_export = queryset_de_l_export.select_related('resource', 'user')

        # Le total payé est calculé par la base, en une seule requête pour tout l'export.
        # Même règle que Booking.total_paid() : mêmes statuts (STATUTS_DES_LIGNES_PAYEES).
        # Coalesce : une réservation sans ligne payée vaut 0, pas None.
        # Lu par BookingExportResource.dehydrate_total_paye.
        # / Total paid summed by the database in one query, same rule as total_paid().
        lignes_payees = Q(lignearticles__status__in=Booking.STATUTS_DES_LIGNES_PAYEES)
        queryset_de_l_export = queryset_de_l_export.annotate(
            total_paye_en_centimes=Coalesce(
                Sum('lignearticles__total_ttc', filter=lignes_payees),
                0,
            )
        )
        return queryset_de_l_export

    # INDISPENSABLE : user reste en lecture seule. Les utilisateurs sont partagés entre
    # tous les lieux (AuthBillet est en SHARED_APPS). Modifiable, ce champ devient une
    # liste déroulante de TOUS les comptes de l'instance : page très lente, et emails
    # des autres lieux visibles par l'admin.
    # / user MUST stay read-only: users are shared across all tenants. Editable, it
    # renders a select of every account of the instance (slow, leaks other venues' emails).
    # motif_du_refus : écrit par le bouton « Refuser » du panneau, jamais à la main.
    # / motif_du_refus: written by the panel's "Refuse" button, never by hand.
    readonly_fields = ["user", "motif_du_refus"]

    # Panneau « Valider / Refuser » d'une demande à validation manuelle, affiché AVANT
    # le formulaire. Les boutons appellent booking/views.py (admin_accept, admin_refuse).
    # / "Accept / Refuse" panel for a manual validation request, shown BEFORE the form.
    change_form_before_template = "admin/booking/actions_panel.html"

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        """
        Donne au panneau d'actions le booking et ce qu'il doit afficher.
        / Gives the action panel the booking and what it must show.

        LOCALISATION : Administration/admin/resources.py

        Contexte du panneau (admin/booking/actions_panel.html) :
        - booking_du_panneau : le booking, seulement si c'est une demande non payée
          (en attente, ou validée sans paiement). Sinon le panneau ne s'affiche pas.
        - tarif_de_la_demande : le tarif du créneau, pour l'information « adhésion ».
        - montant_de_la_demande : le montant de la ligne en centimes. Pour un prix
          libre, c'est le montant proposé par la personne.
        - lien_de_paiement : l'adresse envoyée par mail (BookingViewSet.pay).

        À l'affichage (GET) de n'importe quelle réservation, les autres occupants du
        créneau sont signalés en haut de page (_avertir_si_le_creneau_est_occupe).
        / On display (GET) of any booking, the slot's other occupants are flagged.
        """
        extra_context = extra_context or {}
        if object_id:
            booking = Booking.objects.select_related("user", "resource").filter(pk=object_id).first()
            if booking is not None and booking.est_une_demande_non_payee():
                extra_context["booking_du_panneau"] = booking

                ligne_du_creneau = booking.lignearticles.select_related("pricesold__price").first()
                if ligne_du_creneau is not None:
                    extra_context["tarif_de_la_demande"] = ligne_du_creneau.pricesold.price
                    extra_context["montant_de_la_demande"] = ligne_du_creneau.total_ttc

                domaine_du_lieu = connection.tenant.get_primary_domain().domain
                extra_context["lien_de_paiement"] = f"https://{domaine_du_lieu}/booking/{booking.pk}/pay/"

            # INDISPENSABLE : seulement en GET. En POST (bouton « Enregistrer »), l'admin
            # redirige : les avertissements s'afficheraient sur la page suivante, en plus
            # de ceux de son propre GET.
            # / GET only: on POST the admin redirects, the warnings would show twice.
            if booking is not None and request.method == "GET":
                self._avertir_si_le_creneau_est_occupe(request, booking)

        return super().changeform_view(request, object_id, form_url, extra_context)

    def _horaire_lisible(self, debut, fin):
        """
        Rend un horaire lisible, à l'heure du lieu : « Sam 5 mars 2035 10:00 → 12:00 ».
        Si la fin tombe un autre jour, la date de fin est écrite en entier.
        / Returns a readable time range, in the venue's time zone.

        LOCALISATION : Administration/admin/resources.py
        """
        # Les dates en base sont en UTC : localtime les passe au fuseau du lieu.
        # / Dates are stored in UTC: localtime converts them to the venue's time zone.
        debut_local = timezone.localtime(debut)
        jour_de_la_semaine_abrege = date_format(debut_local, "D").capitalize()
        horaire = f"{jour_de_la_semaine_abrege} {date_format(debut_local, 'DATETIME_FORMAT')}"

        if fin is None:
            return horaire

        fin_locale = timezone.localtime(fin)
        fin_le_meme_jour = fin_locale.date() == debut_local.date()
        if fin_le_meme_jour:
            return f"{horaire} → {date_format(fin_locale, 'TIME_FORMAT')}"
        return f"{horaire} → {date_format(fin_locale, 'DATETIME_FORMAT')}"

    def _avertir_si_le_creneau_est_occupe(self, request, booking):
        """
        Signale en haut de la fiche ce qui occupe déjà le créneau de cette réservation.
        Ce sont des AVERTISSEMENTS : rien n'est bloqué, l'admin décide.
        / Flags at the top of the page what already occupies this booking's slot.
        Warnings only: nothing is blocked, the admin decides.

        LOCALISATION : Administration/admin/resources.py

        Appelée par changeform_view, en GET seulement.

        Deux avertissements possibles :
        1. Les autres réservations de la MÊME ressource sur le créneau, avec leur
           statut et la personne qui les a faites (blocages admin compris). Elles sont
           lues avec le filtre du moteur (get_existing_bookings_for_resource) : ce sont
           les réservations qui occupent vraiment la ressource. Une réservation annulée
           ou refusée n'y est pas.
        2. Les événements du lieu sur le créneau. Ceux qui bloquent cette ressource
           sont marqués. Les actions bénévoles ne sont pas listées : elles ont lieu
           pendant leur événement parent et noieraient l'avertissement.

        Un événement sans date de fin compte comme un instant : il chevauche le
        créneau s'il commence pendant celui-ci.
        / An event without an end date is an instant: it overlaps if it starts
        during the slot.
        """
        debut = booking.start_datetime
        fin = booking.end_datetime

        # 1. Les autres réservations de la même ressource.
        # / 1. The other bookings of the same resource.
        autres_reservations_sur_le_creneau = (
            get_existing_bookings_for_resource(booking.resource, window=Interval(start=debut, end=fin))
            .exclude(pk=booking.pk)
            .select_related("user")
            .order_by("start_datetime")
        )

        lignes_des_reservations = []
        for autre_reservation in autres_reservations_sur_le_creneau:
            # Le nom saisi à la réservation d'abord, sinon celui du compte. L'e-mail
            # est toujours affiché : c'est lui qui identifie la personne.
            # / The name typed when booking first, else the account's. The email is always shown.
            prenom = autre_reservation.first_name or autre_reservation.user.first_name or ""
            nom = autre_reservation.last_name or autre_reservation.user.last_name or ""
            prenom_et_nom = f"{prenom} {nom}".strip()
            if prenom_et_nom:
                qui_a_demande = f"{prenom_et_nom} ({autre_reservation.user.email})"
            else:
                qui_a_demande = autre_reservation.user.email

            url_de_la_fiche = reverse(
                f"{self.admin_site.name}:booking_booking_change", args=[autre_reservation.pk],
            )
            lignes_des_reservations.append(format_html(
                '<a href="{}" style="text-decoration: underline;" '
                'data-testid="booking-warning-creneau-reservation">{}</a> — {} ({})',
                url_de_la_fiche,
                qui_a_demande,
                autre_reservation.get_status_display(),
                self._horaire_lisible(autre_reservation.start_datetime, autre_reservation.end_datetime),
            ))

        if lignes_des_reservations:
            # Chaque ligne est déjà échappée par format_html : la jointure reste sûre.
            # / Each line is already escaped by format_html: joining them stays safe.
            messages.warning(request, format_html(
                _("La ressource « {ressource} » a d'autres réservations sur ce créneau : {reservations}."),
                ressource=booking.resource.name,
                reservations=mark_safe(" ; ".join(lignes_des_reservations)),
            ))

        # 2. Les événements du lieu sur le créneau.
        # / 2. The venue's events in the slot.
        evenements_sur_le_creneau = (
            Event.objects.annotate(fin_ou_debut=Coalesce("end_datetime", "datetime"))
            .filter(archived=False, datetime__lt=fin)
            .filter(Q(fin_ou_debut__gt=debut) | Q(datetime=debut))
            .exclude(categorie=Event.ACTION)
            .order_by("datetime")
        )

        liens_des_evenements = []
        for evenement in evenements_sur_le_creneau:
            url_de_la_fiche = reverse(
                f"{self.admin_site.name}:BaseBillet_event_change", args=[evenement.pk],
            )
            evenement_bloque_la_ressource = evenement.ressource_bloquee_id == booking.resource_id
            mention_du_blocage = ""
            if evenement_bloque_la_ressource:
                mention_du_blocage = " — " + str(_("bloque cette ressource"))
            liens_des_evenements.append(format_html(
                '<a href="{}" style="text-decoration: underline;" '
                'data-testid="booking-warning-creneau-evenement">« {} »</a> ({}){}',
                url_de_la_fiche,
                evenement.name,
                self._horaire_lisible(evenement.datetime, evenement.end_datetime),
                mention_du_blocage,
            ))

        if liens_des_evenements:
            # Chaque lien est déjà échappé par format_html : la jointure reste sûre.
            # / Each link is already escaped by format_html: joining them stays safe.
            messages.warning(request, format_html(
                _("Des événements ont lieu sur ce créneau : {evenements}."),
                evenements=mark_safe(" ; ".join(liens_des_evenements)),
            ))

    def save_model(self, request, obj, form, change):
        """
        Pose la date d'annulation quand l'admin passe le statut à annulé.
        La date d'annulation sert au récap du matin.
        Lever un blocage (statut BLOCKED_BY_ADMIN passé à annulé) n'est pas une
        annulation : la date n'est pas posée, le blocage ne sort pas dans le récap.
        / Sets the cancellation date when the admin switches the status to cancelled.
        Lifting a block is not a cancellation: no date, not in the morning recap.

        LOCALISATION : Administration/admin/resources.py
        """
        statut_change = "status" in form.changed_data
        statut_annule = obj.status in (Booking.ADMIN_CANCELED, Booking.USER_CANCELED)
        # Le statut d'avant est relu en base : obj porte déjà le nouveau statut.
        # / The previous status is read from the database: obj already has the new one.
        statut_avant_la_modification = (
            Booking.objects.filter(pk=obj.pk).values_list("status", flat=True).first()
        )
        etait_un_blocage = statut_avant_la_modification == Booking.BLOCKED_BY_ADMIN
        if change and statut_change and statut_annule and obj.annulee_le is None and not etait_un_blocage:
            obj.annulee_le = timezone.now()
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    # Formulaire d'ajout : réservation sur place ou blocage de la ressource.
    # / Add form: on-site booking or resource block.
    add_form = BookingAddForm

    # Un blocage n'a ni personne, ni tarif, ni paiement : ces champs n'apparaissent que
    # pour une réservation. Le motif n'apparaît que pour un blocage.
    # / A block has no person, rate or payment: those fields only show for a booking.
    conditional_fields = {
        "email": "kind == 'booking'",
        "price": "kind == 'booking'",
        "payment_method": "kind == 'booking'",
        "amount": "kind == 'booking'",
        "reason": "kind == 'block'",
    }

    def get_form(self, request, obj=None, **kwargs):
        defaults = {}
        if obj is None:
            defaults["form"] = self.add_form
        defaults.update(kwargs)
        form_class = super().get_form(request, obj, **defaults)
        if obj is None:
            # Le formulaire a besoin de l'administrateur connecté (utilisateur d'un blocage).
            # / The form needs the logged-in admin (user of a block).
            form_class.administrateur = request.user
        return form_class

    def get_readonly_fields(self, request, obj=None):
        # À l'ajout, rien n'est en lecture seule : ces champs n'existent pas dans le formulaire.
        # / On add, nothing is read-only: these fields are not in the add form.
        if obj is None:
            return []
        return super().get_readonly_fields(request, obj)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)



class ResourceInline(TabularInline):
    model = Resource
    extra = 0
    fields = ['name', 'capacity', 'weekly_opening', 'calendar']

    # Un inline a ses propres permissions : sans ces méthodes, Django demande
    # booking.view_resource…, que l'admin d'un lieu n'a pas, et la fiche du groupe
    # s'affiche sans ses ressources.
    # / An inline has its own permissions: without these, a venue admin sees the
    # group page without its resources.
    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    # INDISPENSABLE : on ne crée jamais une ressource depuis la fiche d'un groupe.
    # Une ressource exige un produit, absent de cet inline : la ligne partirait en
    # base sans produit et la page planterait. On crée la ressource dans l'admin
    # Ressources, et on y choisit son groupe.
    # / A resource is never created from a group page: it needs a product, which
    # this inline does not show. Create it from the Resource admin.
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# Pas d'entrée dans le menu latéral : on gère les groupes depuis le formulaire
# d'une ressource. Le menu « ⋮ » à côté du champ « Groupe » ouvre cet admin en
# fenêtre pour ajouter ou modifier un groupe. INDISPENSABLE : sans cet
# enregistrement, ce menu disparaît.
# / Not in the sidebar: groups are managed from the resource form, whose "Group"
# field menu opens this admin in a popup. Keep it registered.
@admin.register(ResourceGroup, site=staff_admin_site)
class ResourceGroupAdmin(ModelAdmin):
    inlines = [ResourceInline]
    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class ResourceAddAdmin(ModelForm):

    # user = forms.ModelChoiceField(
    #     required=True,
    #     queryset=TibilletUser.objects.all(),
    #     empty_label=_("Sélectionnez un utilisateur"),  # Texte affiché par défaut
    #     label="Email",
    #     widget=UnfoldAdminSelect2Widget,
    # )
    #
    # prices = forms.ModelChoiceField(
    #     queryset=Price.objects.filter(product__categorie_article=Product.RESOURCE),
    #     empty_label=_("Sélectionnez un tarif"),  # Texte affiché par défaut
    #     required=True,
    #     widget=UnfoldAdminSelect2Widget,
    #     label=_("Ressource")
    # )

    class Meta:
        model = Resource
        fields = '__all__'
        # fields = ["group","calendar","weekly_opening","capacity","cancellation_deadline_hours","booking_horizon_days"]
        # widgets = {
        #     # "prices": UnfoldAdminSelect2Widget,
        #     "group": UnfoldAdminSelect2Widget,
        #     "calendar": UnfoldAdminSelect2Widget,
        #     "weekly_opening": UnfoldAdminSelect2Widget,
        # }


@admin.register(Resource, site=staff_admin_site)
class ResourceAdmin(ModelAdmin):
    # list_display = ['name', 'get_product_name', 'get_product_tags', 'capacity', 'weekly_opening', 'calendar']
    list_display = ['name', 'capacity', 'weekly_opening', 'calendar']

    # INDISPENSABLE : ConfigurationAdmin.autocomplete_fields cherche les ressources
    # par ici. Sans search_fields, Django refuse de démarrer (admin.E040).
    # / REQUIRED by ConfigurationAdmin.autocomplete_fields (admin.E040 otherwise).
    search_fields = ['name']

    form = ResourceAddAdmin

    autocomplete_fields = [
        # "tag",
        # "thematique",
        # # "options_radio",
        # # "options_checkbox",
        # "carrousel",

        # Le autocomplete fields + many2many ne permet pas de filtrage facile
        # Pour filter les produits de type billet, regarder le get_search_results dans ProductAdmin
        "product",
    ]

    # « Badges à donner » n'est pas dans le formulaire : il a son onglet (app openbadge),
    # ajouté par get_inlines seulement si le module est actif.
    # / "Badges à donner" is not in the form: it has its own tab, when the module is on.
    exclude = ["badges_a_donner"]

    def get_inlines(self, request, obj):
        return inlines_avec_l_onglet_badges(
            super().get_inlines(request, obj), BadgesDeLaRessourceInline
        )

    # La description et le texte du mail de confirmation sont du texte riche :
    # éditeur WYSIWYG d'Unfold.
    # / The description and the confirmation mail text are rich text: Unfold WYSIWYG.
    formfield_overrides = {
        models.TextField: {
            "widget": WysiwygWidget,
        }
    }

    @admin.display(description=_('Product Name'))
    def get_product_name(self, obj):
        return obj.product.name

    def save_model(self, request, obj, form, change):
        # INDISPENSABLE : la description est rendue avec |safe sur la page publique.
        # On nettoie tous les TextField (clean_html) avant d'enregistrer, contre le XSS.
        # / REQUIRED: the description is rendered with |safe. Sanitize against XSS.
        sanitize_textfields(obj)
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)
