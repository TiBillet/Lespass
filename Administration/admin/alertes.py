"""
Administration des alertes (app alertes).
/ Admin for the alerts (alertes app).

LOCALISATION : Administration/admin/alertes.py

Spec : TECH_DOC/SESSIONS/ALERTES_ADMIN/SPEC.md (§8)

Ce module est importé par Administration/admin_tenant.py pour son effet de bord :
son décorateur @admin.register enregistre AlerteAdmin sur staff_admin_site.
/ Imported by admin_tenant.py for its side effect (@admin.register).

La liste est en lecture seule : les alertes sont écrites par le code
(alertes.services.signaler_aux_admins), jamais à la main. L'admin du lieu peut
seulement supprimer des lignes, pour faire du ménage.
Le titre de la rubrique « Alertes à régler » du récap du matin mène ici.
/ Read-only list: alerts are written by code. The admin can only delete rows.
"""

from django.contrib import admin
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from unfold.decorators import display

from Administration.admin.base import ModelAdmin
from Administration.admin.site import staff_admin_site
from alertes.models import Alerte
from ApiBillet.permissions import TenantAdminPermissionWithRequest


@admin.register(Alerte, site=staff_admin_site)
class AlerteAdmin(ModelAdmin):
    """
    Le journal des alertes du lieu, en lecture seule.
    / The venue's alert log, read-only.
    """

    compressed_fields = True

    list_display = [
        "libelle_de_l_alerte",
        "nombre",
        "premiere_le",
        "derniere_le",
        "envoyee_dans_le_recap",
    ]
    list_filter = ["envoyee_dans_le_recap"]
    fields = [
        "libelle_de_l_alerte",
        "nombre",
        "premiere_le",
        "derniere_le",
        "lien_cliquable",
        "envoyee_dans_le_recap",
        "detail",
    ]
    readonly_fields = fields

    @display(description=_("Alerte"))
    def libelle_de_l_alerte(self, alerte):
        return alerte.libelle()

    @display(description=_("Page à ouvrir"))
    def lien_cliquable(self, alerte):
        # Un chemin de l'admin du lieu : un lien relatif suffit.
        # / A path in the venue admin: a relative link is enough.
        if not alerte.lien:
            return "-"
        # Style en ligne : le Tailwind d'Unfold n'a pas nos classes sur mesure.
        # / Inline style: Unfold's Tailwind bundle lacks custom classes.
        return format_html(
            '<a href="{}" style="color: var(--color-primary-600); '
            'text-decoration: underline;" data-testid="alerte-lien-page-a-ouvrir">{}</a>',
            alerte.lien,
            alerte.lien,
        )

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False
