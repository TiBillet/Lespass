import logging

from django import forms
from django.contrib import admin, messages
from django.db import connection
from django.forms import ModelForm, HiddenInput
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
# ModelAdmin vient de Administration/admin/base.py : c'est le ModelAdmin
# d'Unfold plus le placeholder de recherche tire de search_fields.
# / Project ModelAdmin: Unfold's, plus the search placeholder.
from Administration.admin.base import ModelAdmin
from unfold.contrib.filters.admin import RelatedDropdownFilter
from unfold.decorators import display

from Administration.admin.site import staff_admin_site
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from BaseBillet.models import Product, Price, PromotionalCode, MembershipProduct
from Customers.models import Client
from fedow_public.models import AssetFedowPublic as Asset, AssetFedowPublic

logger = logging.getLogger(__name__)


@admin.register(PromotionalCode, site=staff_admin_site)
class PromotionalCodeAdmin(ModelAdmin):
    compressed_fields = True
    warn_unsaved_form = True

    list_display = (
        "name",
        "product",
        "discount_rate",
        "is_active",
        "nombre_d_utilisations",
        "usage_limit",
        "remaining_uses",
        "date_created",
    )

    fields = (
        "name",
        "product",
        "discount_rate",
        "is_active",
        "usage_limit",
        "nombre_d_utilisations",
    )

    readonly_fields = ("nombre_d_utilisations",)

    # Filtre en liste déroulante avec recherche (Unfold), envoyé par le bouton « Filtrer ».
    # Une liste de liens devient illisible dès qu'il y a beaucoup de choix.
    # / Searchable dropdown filter (Unfold), sent by the "Filter" button.
    list_filter = ["is_active", ("product", RelatedDropdownFilter)]
    search_fields = ["name", "product__name"]
    ordering = ("-date_created",)

    # pas d'auto complete sinon le formfield_for_foreignkey ne fonctionne pas, il faudra passer par le get_search_results coté ProductAdmin
    # autocomplete_fields = ['product']

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if (
                db_field.name == "product"
        ):  # Replace 'user_field' with your actual field name
            # Pas de code promo sur un pass. / No promo code on a pass.
            kwargs["queryset"] = Product.objects.filter(
                archive=False, categorie_article=Product.BILLET, est_un_pass=False
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @display(description=_("Utilisations"))
    def nombre_d_utilisations(self, obj):
        """
        Colonne et champ en lecture seule : billets vendus avec ce code.
        Le calcul est dans PromotionalCode.nombre_d_utilisations()
        (BaseBillet/models.py). Une requête par code affiché.
        / Column and read-only field: tickets sold with this code.
        """
        # Fiche d'ajout : le code n'existe pas encore en base.
        # / Add form: the code is not in the database yet.
        if obj._state.adding:
            return 0
        return obj.nombre_d_utilisations()

    @display(description=_("Remaining uses"))
    def remaining_uses(self, obj):
        remaining = obj.remaining_uses()
        if remaining is None:
            return _("Unlimited")
        return remaining

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class PriceChangeForm(ModelForm):
    # Le formulaire pour changer un prix lorsque l'on clic sur modification
    class Meta:
        model = Price
        fields = (
            "name",
            "product",
            "prix",
            "free_price",
            # FROM V2 : ADD LATER
            #"contenance",
            "subscription_type",
            "recurring_payment",
            "iteration",
            "order",
            "publish",
            "max_per_user",
            "stock",
            "adhesions_obligatoires",
            # topup when paid :
            "fedow_reward_enabled",
            "fedow_reward_asset",
            "fedow_reward_amount",
        )

    def clean_recurring_payment(self):
        cleaned_data = self.cleaned_data  # récupère les donnée au fur et a mesure des validation, attention a l'ordre des fields
        recurring_payment = cleaned_data.get("recurring_payment")
        if recurring_payment:
            data = self.data  # récupère les data sans les avoir validé

            if hasattr(self.instance, "product"):
                categorie_product = self.instance.product.categorie_article
            elif self.cleaned_data.get("product"):
                categorie_product = self.cleaned_data["product"].categorie_article
            else:
                raise forms.ValidationError(_("No product ?"), code="invalid")

            if categorie_product:
                if categorie_product != Product.ADHESION:
                    raise forms.ValidationError(
                        _(
                            "A recurring payment plan must have a membership-type product."
                        ),
                        code="invalid",
                    )

            if data.get("subscription_type") not in [
                Price.DAY,
                Price.WEEK,
                Price.MONTH,
                Price.CAL_MONTH,
                Price.YEAR,
            ]:
                raise forms.ValidationError(
                    _(
                        "A recurring payment must have a membership term. Re-enter the term just above."
                    ),
                    code="invalid",
                )

        return recurring_payment

    def clean(self):
        cleaned_data = super().clean()
        # Pas de tarif entre 0 et 1 € pour un produit vendu en ligne : minimum
        # imposé par Stripe. Un article vendu seulement en caisse n'a pas cette
        # limite (Product.est_vendu_en_ligne). Le produit est celui du formulaire,
        # sinon celui du tarif modifié.
        # / No price between 0 and 1 € for an online product (Stripe minimum).
        prix = cleaned_data.get("prix")
        produit = cleaned_data.get("product") or getattr(self.instance, "product", None)
        produit_vendu_en_ligne = produit is not None and produit.est_vendu_en_ligne()
        if produit_vendu_en_ligne and prix is not None and 0 < prix < 1:
            self.add_error("prix", _("A rate cannot be between 0€ and 1€"))
        return cleaned_data

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # On cache les options réservés aux adhésions
        try:
            instance: Price = kwargs.get("instance")
            if instance.product.categorie_article != Product.ADHESION:
                self.fields["subscription_type"].widget = HiddenInput()
                self.fields["recurring_payment"].widget = HiddenInput()
                self.fields["iteration"].widget = HiddenInput()
                # La validation manuelle sert aux adhésions et aux ressources.
                # / Manual validation applies to memberships and resources.
                if instance.product.categorie_article != Product.RESOURCE:
                    self.fields["manual_validation"].widget = HiddenInput()
                self.fields[
                    "product"
                ].widget = HiddenInput()  # caché sauf si bouton + en haut a droite
                # Filtrage des produits : uniquement des produits adhésions.
                # Possible facilement car Foreign Key (voir get_search_results dans ProductAdmin)
                self.fields["adhesions_obligatoires"].queryset = MembershipProduct.objects.filter(
                    archive=False,
                )
                # Pas de bouton "+" pour creer un produit depuis ce champ
                # / No "add" button to create a product from this field
                self.fields["adhesions_obligatoires"].widget.can_add_related = False
            elif (
                    instance.product.categorie_article == Product.ADHESION
            ):  # si c'est un produit qui n'est pas l'adhésion
                self.fields[
                    "product"
                ].widget = HiddenInput()  # caché sauf si bouton + en haut a droite
                self.fields[
                    "adhesions_obligatoires"
                ].widget = forms.MultipleHiddenInput()

        except AttributeError as e:
            # NoneType' object has no attribute 'product
            logger.info(f"Formulaire add : {e} ")
        except Exception as e:
            logger.error(f"Error in PriceChangeForm __init__ : {e}")
            raise e

        client: Client = connection.tenant
        # Limit the Asset choices to local tokens, time, and fidelity
        self.fields["fedow_reward_asset"].queryset = AssetFedowPublic.objects.filter(
            category__in=[
                Asset.TOKEN_LOCAL_FIAT,
                Asset.TOKEN_LOCAL_NOT_FIAT,
                Asset.TIME,
                Asset.FIDELITY,
            ],
            archive=False,
            origin=client,
        )

        # Improve display label: show name, currency and category
        def _label(obj):
            try:
                return (
                    f"{obj.name} ({obj.currency_code}) - {obj.get_category_display()}"
                )
            except Exception:
                return str(obj)

        self.fields["fedow_reward_asset"].label_from_instance = _label


@admin.register(Price, site=staff_admin_site)
class PriceAdmin(ModelAdmin):
    compressed_fields = True  # Default: False
    warn_unsaved_form = True  # Default: False
    form = PriceChangeForm
    autocomplete_fields = ["adhesions_obligatoires"]

    search_fields = ['name']

    conditional_fields = {
        "iteration": "recurring_payment == true",
        "commitment": "iteration > 0",
    }

    fieldsets = (
        (
            _("General"),
            {
                "fields": (
                    "name",
                    "product",
                    ("prix", "free_price"),
                    "subscription_type",
                    ("recurring_payment", "iteration", "commitment"),
                    "manual_validation",
                    "order",
                    "max_per_user",
                    "stock",
                    "adhesions_obligatoires",
                    "publish",
                ),
                "classes": ["tab"],
            },
        ),
        (
            _("Triggers"),
            {
                "fields": (
                    "fedow_reward_enabled",
                    "reward_on_ticket_scanned",
                    "fedow_reward_asset",
                    "fedow_reward_amount",
                ),
                "classes": ["tab"],
            },
        ),
    )

    # FROM V2 : def get_fieldset to add later
    # def get_fieldsets(self, request, obj=None):
    #     # Ajouter le champ contenance uniquement pour les tarifs
    #     # d'articles POS de type vente (methode_caisse=VT).
    #     # / Add contenance field only for POS sale product prices.
    #     fieldsets = list(super().get_fieldsets(request, obj))
    #     if obj and obj.product and obj.product.methode_caisse == Product.VENTE:
    #         general_fields = list(fieldsets[0][1]["fields"])
    #         # Insérer contenance juste après le prix
    #         # / Insert contenance right after price
    #         prix_index = next(
    #             (
    #                 i
    #                 for i, f in enumerate(general_fields)
    #                 if f == ("prix", "free_price") or f == "prix"
    #             ),
    #             None,
    #         )
    #         if prix_index is not None and "contenance" not in general_fields:
    #             general_fields.insert(prix_index + 1, "contenance")
    #             fieldsets[0] = (
    #                 fieldsets[0][0],
    #                 {**fieldsets[0][1], "fields": tuple(general_fields)},
    #             )
    #     return fieldsets

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        # Breadcrumb : afficher "Produits > [nom du produit]" au lieu de "Tarifs > [nom du tarif]"
        extra_context = extra_context or {}
        if object_id:
            price = Price.objects.select_related("product").filter(pk=object_id).first()
            if price:
                extra_context["opts"] = Product._meta
                extra_context["original"] = price.product
        return super().changeform_view(request, object_id, form_url, extra_context)

    def response_change(self, request, obj):
        # Après sauvegarde d'un tarif, rediriger vers la page du produit parent avec un message de succès
        # / After saving a price, redirect to the parent product page with a success message
        self.message_user(
            request,
            _('The price "%(name)s" was changed successfully.') % {"name": obj},
            messages.SUCCESS,
            )
        product_url = reverse(
            "staff_admin:BaseBillet_product_change", args=[obj.product.pk]
        )
        return redirect(product_url)

    def get_queryset(self, request):
        # Un tarif archivé (« supprimé ») n'est plus jamais affiché dans l'admin.
        # / An archived ("deleted") price is never shown in the admin again.
        return super().get_queryset(request).filter(archived=False)

    def get_deleted_objects(self, objs, request):
        """
        Prépare la page « Êtes-vous sûr ? » avant la suppression d'un tarif.
        / Builds the "Are you sure?" page before deleting a price.

        LOCALISATION : Administration/admin/prices.py

        Par défaut, Django liste ici les objets protégés (PriceSold, Membership)
        et bloque la suppression. Pour un tarif, rien n'est effacé :
        Price.delete() archive le tarif. On ne renvoie donc aucun objet protégé.

        :return: (objets affichés, nombre par modèle, permissions manquantes, objets protégés)
        """
        tarifs_qui_seront_archives = []
        for tarif in objs:
            tarifs_qui_seront_archives.append(
                _("%(name)s (will be archived, past sales are kept)") % {"name": tarif}
            )
        nombre_par_modele = {Price._meta.verbose_name_plural: len(tarifs_qui_seront_archives)}
        permissions_manquantes = set()
        objets_proteges = []
        return tarifs_qui_seront_archives, nombre_par_modele, permissions_manquantes, objets_proteges

    def delete_queryset(self, request, queryset):
        # queryset.delete() effacerait vraiment les lignes sans passer par Price.delete().
        # On appelle donc delete() sur chaque tarif, un par un, pour l'archiver.
        # / queryset.delete() would bypass Price.delete(): archive each price one by one.
        for tarif in queryset:
            tarif.delete()

    def response_delete(self, request, obj_display, obj_id):
        # Après l'archivage, on revient sur la page du produit parent.
        # Le tarif existe encore en base (il est archivé), on peut donc retrouver son produit.
        # / After archiving, go back to the parent product page.
        tarif_archive = Price.objects.filter(pk=obj_id).first()
        if tarif_archive is None:
            return super().response_delete(request, obj_display, obj_id)

        self.message_user(
            request,
            _('The price "%(name)s" was archived. Past sales are kept.') % {"name": obj_display},
            messages.SUCCESS,
        )
        product_url = reverse(
            "staff_admin:BaseBillet_product_change", args=[tarif_archive.product_id]
        )
        return redirect(product_url)

    def has_delete_permission(self, request, obj=None):
        # « Supprimer » un tarif l'archive. Voir Price.delete() dans BaseBillet/models.py.
        # / "Deleting" a price archives it. See Price.delete().
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)
