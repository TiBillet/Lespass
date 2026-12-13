import logging

from django.contrib import messages
from django.db import models
from django.http import HttpResponseNotAllowed, HttpResponseRedirect
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from unfold.sites import UnfoldAdminSite

from Administration.utils import clean_html, normaliser_html_editeur
from ApiBillet.permissions import TenantAdminPermissionWithRequest

logger = logging.getLogger(__name__)


def sanitize_textfields(instance: models.Model) -> None:
    """Sanitize all TextField values on a model instance in-place using clean_html.
    Only string values are sanitized; None and non-string values are ignored.

    Nettoie chaque TextField (clean_html, contre le XSS), puis range le HTML
    (normaliser_html_editeur : lignes vides de début et de fin, blocs vides,
    listes coupées). Le texte se répare donc au premier enregistrement.
    / Sanitizes each TextField, then tidies the HTML.
    """
    # pass
    for field in instance._meta.get_fields():
        if isinstance(field, models.TextField):
            field_name = field.name
            if hasattr(instance, field_name):
                value = getattr(instance, field_name)
                if isinstance(value, str) and value:
                    html_nettoye = clean_html(value)
                    setattr(instance, field_name, normaliser_html_editeur(html_nettoye))


class StaffAdminSite(UnfoldAdminSite):
    # Titre de la page d'accueil de l'admin. Sans lui, Django affiche
    # « Site d'administration », qui ne dit rien de ce qu'on y trouve.
    # / Without this, Django shows its generic "Site administration".
    index_title = _("Tableau de bord")

    def login(self, request, extra_context=None):
        """
        Redirect admin login to the root URL for better security.
        """
        messages.add_message(request, messages.WARNING, _("Please login to access this page."))
        return HttpResponseRedirect('/')

    def logout(self, request, extra_context=None):
        """
        Bouton « Se déconnecter » de l'admin : déconnexion de partout.
        / Admin logout button: logs the person out everywhere.

        LOCALISATION : Administration/admin/site.py

        `AdminSite.logout` ne ferme que la session de ce navigateur. Avant lui,
        `deconnecter_de_partout()` ferme toutes les sessions du compte : tous
        les lieux et le guichet (AuthBillet/models.py). Même règle que la vue
        `deconnexion` du site (BaseBillet/views.py).
        / Closes every session of the account, then Django's admin logout.

        POST obligatoire : Django 4.2 accepte encore le GET sur la déconnexion
        de l'admin. En GET, une page d'un autre site pourrait déconnecter la
        personne de partout. Le bouton d'Unfold envoie un POST avec le jeton CSRF.
        / POST only: Django 4.2 still accepts GET here, a third-party page could fire it.
        """
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        if request.user.is_authenticated:
            request.user.deconnecter_de_partout()
        return super().logout(request, extra_context)

    def has_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def get_urls(self):
        """
        Ajoute la route des pages de module au scope /admin/.
        / Adds the module landing pages to the /admin/ scope.

        LOCALISATION : Administration/admin/site.py

        La sidebar est rangee par domaine et n'affiche qu'UN lien par module.
        Ce lien mene ici : une page qui liste les admins du module, rangees
        sous les onglets Gerer / Configurer / Analyser.
        / The sidebar shows one link per module; it points here.

        L'import est fait dans la methode et non en tete de fichier : au
        moment ou ce module est charge, l'admin n'est pas encore prete et un
        import global provoquerait un import circulaire.
        / Local import: a module-level one would be circular.
        """
        from django.urls import path

        from Administration.admin.dashboard import (
            page_de_domaine,
            page_de_module,
            page_des_modules,
        )
        from seo.views_observatoire import page_observatoire

        routes_des_modules = [
            # La page « Modules » : les cartes et les interrupteurs de tous les
            # modules (menu « Configuration generale »).
            # / The "Modules" page: every module card and switch.
            path(
                "modules/",
                self.admin_view(page_des_modules),
                name="page_des_modules",
            ),
            path(
                "module/<slug:slug>/",
                self.admin_view(page_de_module),
                name="page_de_module",
            ),
            path(
                "domaine/<slug:cle>/",
                self.admin_view(page_de_domaine),
                name="page_de_domaine",
            ),
            # Observatoire des instances : LECTURE SEULE, reservee au superadmin
            # (controle dans la vue : admin_view laisse passer tout admin du lieu).
            # Aucune route ne lance le calcul (cf. TECH_DOC/SESSIONS/OBSERVATOIRE/).
            # / Instance observatory: read-only, superadmin only (checked in the view).
            path(
                "observatoire/",
                self.admin_view(page_observatoire),
                name="observatoire",
            ),
        ]
        return routes_des_modules + super().get_urls()

    def app_index(self, request, app_label, extra_context=None):
        """
        Les pages generiques des applications Django ne sont jamais affichees.
        / The generic Django app pages are never shown.

        LOCALISATION : Administration/admin/site.py

        /admin/BaseBillet/, /admin/laboutik/, etc. listent a plat tous les
        modeles d'une application Django. Ce decoupage est technique : il ne
        correspond pas a la navigation Domaines -> Modules de la sidebar.
        On renvoie donc vers le tableau de bord.

        On garde la ROUTE et on ne change que la VUE : Unfold et Django
        fabriquent des liens vers ces pages (reverse("...:app_list")). Si la
        route disparaissait, ces reverse() leveraient NoReverseMatch, donc une
        erreur 500 sur les pages qui les utilisent.
        / Keep the route, change the view: removing it would make Unfold's and
          Django's reverse("...:app_list") raise NoReverseMatch (500).
        """
        return HttpResponseRedirect(reverse(f"{self.name}:index"))

    # FROM V2 : TO ADD ONE DAY
    # def get_urls(self):
    #     """
    #     Ajoute les routes custom Phase 2 (bank transfers) au scope /admin/.
    #     / Adds Phase 2 custom routes (bank transfers) to /admin/ scope.
    #     """
    #     from django.urls import path
    #     from Administration import views_bank_transfers
    #
    #     custom_urls = [
    #         path(
    #             "bank-transfers/",
    #             self.admin_view(
    #                 views_bank_transfers.BankTransfersViewSet.as_view({
    #                     "get": "list", "post": "create",
    #                 })
    #             ),
    #             name="bank_transfers_dashboard",
    #         ),
    #         path(
    #             "bank-transfers/historique/",
    #             self.admin_view(
    #                 views_bank_transfers.BankTransfersViewSet.as_view({
    #                     "get": "historique",
    #                 })
    #             ),
    #             name="bank_transfers_historique",
    #         ),
    #         path(
    #             "bank-transfers/historique-tenant/",
    #             self.admin_view(
    #                 views_bank_transfers.BankTransfersViewSet.as_view({
    #                     "get": "historique_tenant",
    #                 })
    #             ),
    #             name="bank_transfers_historique_tenant",
    #         ),
    #     ]
    #     return custom_urls + super().get_urls()


staff_admin_site = StaffAdminSite(name='staff_admin')
