"""
Admin Unfold pour l'app comptabilite : la liste des clôtures, la fiche d'une clôture
(son rapport stocké), le rapport temps réel et les exports.
/ Unfold admin for the comptabilite app: closures list, closure page (its stored
report), real-time report and exports.

LOCALISATION : comptabilite/admin.py

FLUX :
- fiche d'une clôture : `changeform_view` → `sections_pour_affichage(rapport_json)`
  (comptabilite/presentation.py) → gabarit `comptabilite/admin/change_form_before.html`
  → `_sections_rapport.html` ;
- rapport temps réel : `rapport_temps_reel` →
  `RapportDesVentes(debut, fin, mode=...).rapport_x()` (comptabilite/rapport.py)
  → `sections_pour_affichage` → gabarit `comptabilite/views/rapport_temps_reel.html`
  → `_sections_rapport.html`.
/ Flow: closure page and real-time report both go through sections_pour_affichage.
"""
from django import forms
from django.contrib import admin, messages
from django.forms import ModelForm
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from unfold.widgets import UnfoldAdminEmailInputWidget

# ModelAdmin vient de Administration/admin/base.py : c'est le ModelAdmin
# d'Unfold plus le placeholder de recherche tire de search_fields.
# / Project ModelAdmin: Unfold's, plus the search placeholder.
from Administration.admin.base import ModelAdmin, SingletonAdmin

from Administration.admin.site import staff_admin_site
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from AuthBillet.utils import get_or_create_user

from comptabilite.fec import generer_fec_cloture
from comptabilite.models import ClotureCaisse, ConfigurationDesRapports
from comptabilite.presentation import euros_a_la_francaise, sections_pour_affichage
from comptabilite.rapport import (
    MODE_CALENDAIRE,
    MODE_SERVICE,
    RapportDesVentes,
    heure_de_la_premiere_avance_non_cloturee,
)
from comptabilite.ventilation import EcritureDesequilibree
from laboutik.plan_comptable import CompteComptableManquant


# Helpers d'affichage definis AU NIVEAU MODULE (pas methodes de classe).
# Unfold wrappe les methodes d'un ModelAdmin avec son systeme @action, ce qui
# peut causer des bugs sur des helpers internes. (cf. tests/PIEGES.md)
# / Display helpers defined AT MODULE LEVEL (not class methods). Unfold wraps
# ModelAdmin methods via @action which can break internal helpers.


def _parse_datetime_param(value, defaut, fuseau_du_lieu):
    """
    Parse une string ISO (depuis un GET param ou <input type="datetime-local">)
    en datetime aware. Si invalide ou vide, retourne defaut.
    / Parse an ISO string into an aware datetime. Falls back to defaut if invalid.

    Format attendu : 'YYYY-MM-DDTHH:MM' (input HTML5 datetime-local, sans tz).
    Une heure saisie sans fuseau est une heure du LIEU (`fuseau_du_lieu`), jamais
    celle du serveur.
    / A typed hour without time zone is the venue's hour, never the server's.
    """
    if not value:
        return defaut
    try:
        from datetime import datetime
        from django.utils import timezone
        dt = datetime.fromisoformat(value)
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt, fuseau_du_lieu)
        return dt
    except (ValueError, TypeError):
        return defaut


def _telecharger(bytes_data, filename, content_type):
    """
    Construit une HttpResponse de telechargement (Content-Disposition: attachment).
    / Build an HttpResponse for download (attachment).
    """
    from django.http import HttpResponse
    response = HttpResponse(bytes_data, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@admin.register(ClotureCaisse, site=staff_admin_site)
class ClotureCaisseAdmin(ModelAdmin):
    """
    Admin read-only pour les clotures comptables.
    / Read-only admin for accounting closures.
    """

    # Conventions projet Unfold (non negociables, cf. skill unfold §22).
    # / Project Unfold conventions (mandatory).
    compressed_fields = True
    warn_unsaved_form = True

    list_display = (
        "datetime_fin",
        "niveau",
        "numero_sequentiel",
        "responsable",
        "ca_ttc",
        "nombre_transactions",
    )
    list_filter = ("niveau",)
    search_fields = ("responsable__email",)
    ordering = ("-datetime_fin",)

    # Aucun fieldset : l'edition est interdite. La fiche detail affiche le rapport
    # via change_form_before_template (rendu AVANT les fieldsets, qui sont caches en CSS).
    # / No fieldset: editing forbidden. Detail view shows the report via
    # change_form_before_template (rendered BEFORE fieldsets, hidden via CSS).
    fieldsets = ()
    change_form_before_template = "comptabilite/admin/change_form_before.html"
    list_before_template = "comptabilite/admin/changelist_before.html"

    def changelist_view(self, request, extra_context=None):
        """
        Ajoute l'adresse de l'export fiscal (archive LNE) au bandeau de la liste.
        L'archive couvre toutes les origines (en ligne, admin, caisse, tireuse) : le
        bouton est proposé à TOUS les lieux, avec ou sans module caisse. Il pointe vers
        la route de cet admin (`export_fiscal`), jamais vers celle de la caisse, gardée
        par le module caisse.
        / Adds the fiscal export address to the list banner, for EVERY venue: the
        archive covers every origin. It points to this admin's route.
        """
        extra_context = extra_context or {}
        extra_context["export_fiscal_url"] = reverse(
            "staff_admin:comptabilite_cloturecaisse_export_fiscal"
        )
        # La page des réglages des envois (récap du matin, rapports H/M/A).
        # / The mail settings page.
        extra_context["reglages_des_envois_url"] = reverse(
            "staff_admin:comptabilite_configurationdesrapports_changelist"
        )
        return super().changelist_view(request, extra_context)

    def export_fiscal(self, request):
        """
        L'export fiscal depuis l'admin : GET rend le formulaire (partiel HTMX chargé
        dans le bandeau de la liste), POST rend l'archive ZIP signée.
        / The fiscal export from the admin: GET = the form, POST = the signed ZIP.

        LOCALISATION : comptabilite/admin.py

        La logique de l'envoi (période, archive, journal) est celle de la caisse, en
        un seul endroit : `laboutik/archivage.py` `reponse_de_l_export_fiscal`.
        / The POST logic is shared with the register route, in one place.
        """
        from django.shortcuts import render

        from laboutik.archivage import reponse_de_l_export_fiscal

        if request.method == "POST":
            return reponse_de_l_export_fiscal(request)

        adresse_de_la_liste_des_clotures = reverse(
            "staff_admin:comptabilite_cloturecaisse_changelist"
        )
        return render(
            request,
            "admin/cloture/export_fiscal_form.html",
            {
                "form_action_url": request.path,
                "cancel_url": request.headers.get(
                    "HX-Current-URL", adresse_de_la_liste_des_clotures
                ),
            },
        )

    def get_urls(self):
        """
        Ajoute la route /rapport-temps-reel/ AVANT les routes standard de l'admin.
        L'ordre est important : sinon Django interpreterait 'rapport-temps-reel' comme un UUID.
        / Add /rapport-temps-reel/ BEFORE standard admin routes (order matters).
        """
        from django.urls import path
        urls = super().get_urls()
        custom = [
            path(
                "rapport-temps-reel/",
                self.admin_site.admin_view(self.rapport_temps_reel),
                name="comptabilite_cloturecaisse_temps_reel",
            ),
            path(
                "export-fiscal/",
                self.admin_site.admin_view(self.export_fiscal),
                name="comptabilite_cloturecaisse_export_fiscal",
            ),
            path(
                "<uuid:object_id>/exporter-csv/",
                self.admin_site.admin_view(self.exporter_csv),
                name="comptabilite_cloturecaisse_csv",
            ),
            path(
                "<uuid:object_id>/exporter-excel/",
                self.admin_site.admin_view(self.exporter_excel),
                name="comptabilite_cloturecaisse_excel",
            ),
            path(
                "<uuid:object_id>/exporter-pdf/",
                self.admin_site.admin_view(self.exporter_pdf),
                name="comptabilite_cloturecaisse_pdf",
            ),
            path(
                "<uuid:object_id>/exporter-fec/",
                self.admin_site.admin_view(self.exporter_fec),
                name="comptabilite_cloturecaisse_fec",
            ),
        ]
        return custom + urls

    def exporter_csv(self, request, object_id):
        """
        Telecharge la cloture au format CSV (sections + totaux).
        / Download the cloture as CSV (sections + totals).
        """
        from django.shortcuts import get_object_or_404
        from comptabilite.csv_export import generer_csv_cloture
        cloture = get_object_or_404(ClotureCaisse, pk=object_id)
        return _telecharger(*generer_csv_cloture(cloture))

    def exporter_excel(self, request, object_id):
        """
        Telecharge la cloture au format Excel (.xlsx).
        / Download the cloture as Excel (.xlsx).
        """
        from django.shortcuts import get_object_or_404
        from comptabilite.excel_export import generer_excel_cloture
        cloture = get_object_or_404(ClotureCaisse, pk=object_id)
        return _telecharger(*generer_excel_cloture(cloture))

    def exporter_pdf(self, request, object_id):
        """
        Telecharge la cloture au format PDF A4 (WeasyPrint).
        / Download the cloture as PDF A4 (WeasyPrint).
        """
        from django.shortcuts import get_object_or_404
        from comptabilite.pdf import generer_pdf_cloture
        cloture = get_object_or_404(ClotureCaisse, pk=object_id)
        return _telecharger(*generer_pdf_cloture(cloture))

    def exporter_fec(self, request, object_id):
        """
        Telecharge la cloture au format FEC (Fichier des Ecritures Comptables,
        norme francaise A47 A-1). Encodage UTF-8 sans BOM, tabulation, 18 colonnes.
        / Download the cloture as FEC (French legal accounting format).

        Refus (compte manquant, écriture déséquilibrée) : rien n'est téléchargé ; un
        message d'erreur s'affiche sur la fiche de la clôture. Un compte manquant
        renvoie à l'écran « Plan complet ? ».
        / Refusal (missing account, unbalanced entry): nothing is downloaded; an error
        message is shown on the closure page.

        Refus AVANT LA MISE EN SERVICE (fiche R §11.4, Q-R3) : la J « reprise » et toute
        H / M / A qui commence avant la mise en service n'ont pas de FEC. L'historique
        repris tient dans une seule J de plusieurs années : son écriture serait fausse.
        Une période qui commence exactement à la mise en service est acceptée. Les
        rapports de ces clôtures restent consultables ; la balance n'est pas refusée
        (QO-2).
        / Refused before the go-live: the "reprise" J and any H / M / A starting before
        it. A period starting exactly at the go-live is accepted.
        """
        from comptabilite.tasks import refus_du_fec_avant_la_mise_en_service

        cloture = get_object_or_404(ClotureCaisse, pk=object_id)
        adresse_de_la_fiche = reverse(
            "staff_admin:comptabilite_cloturecaisse_change", args=[cloture.pk]
        )

        # La règle est partagée avec l'API comptable (spec 06-A, A10).
        # / The rule is shared with the accounting API.
        phrase_du_refus = refus_du_fec_avant_la_mise_en_service(cloture)
        if phrase_du_refus is not None:
            messages.error(request, phrase_du_refus)
            return redirect(adresse_de_la_fiche)

        try:
            contenu, nom_du_fichier, type_du_contenu = generer_fec_cloture(cloture)
        except CompteComptableManquant as compte_manquant:
            messages.error(
                request,
                _(
                    "Export FEC refusé : %(raison)s Voir « Plan complet ? » en tête "
                    "du plan comptable."
                )
                % {"raison": str(compte_manquant)},
            )
            return redirect(adresse_de_la_fiche)
        except EcritureDesequilibree as ecriture_desequilibree:
            messages.error(
                request,
                _("Export FEC refusé : %(raison)s")
                % {"raison": str(ecriture_desequilibree)},
            )
            return redirect(adresse_de_la_fiche)
        return _telecharger(contenu, nom_du_fichier, type_du_contenu)

    def rapport_temps_reel(self, request):
        """
        Vue admin custom : le rapport X (temps réel, jamais stocké) sur une période
        choisie. Les sections du Z sans l'intégrité, plus l'habitus des cartes et les
        opérateurs (`RapportDesVentes.rapport_x()`).
        / Custom admin view: the X report (never stored) over a chosen period.

        Bornes par defaut : le service en cours, de la fin de la derniere cloture
        journaliere (J) a maintenant ; sans J, du plus ancien entre la premiere vente
        reglee du lieu et la premiere part recue sur une addition encore ouverte ; sans
        l'une ni l'autre, maintenant -> maintenant (rapport vide).
        L'utilisateur peut surcharger via les GET params datetime_debut /
        datetime_fin (format ISO 'YYYY-MM-DDTHH:MM', input HTML5 datetime-local).
        Les heures saisies et affichees sont en HEURE DU LIEU
        (`Configuration.get_tzinfo()`), jamais celle du serveur.
        Pas de polling : F5 manuel suffit.
        / Default bounds: the current service, from the end of the last J to now. Hours
        are typed and shown in the venue's time zone.
        """
        from django.db.models import Min
        from django.shortcuts import render
        from django.utils import timezone

        from BaseBillet.models import Configuration
        from BaseBillet.models_vente import Vente

        fuseau_du_lieu = Configuration.get_solo().get_tzinfo()

        # --- Bornes par defaut : depuis la fin de la derniere J, jusqu'a maintenant
        # / Default bounds: from the end of the last J to now
        fin_defaut = timezone.now()
        derniere_j = (
            ClotureCaisse.objects.filter(niveau=ClotureCaisse.NIVEAU_JOURNALIER)
            .order_by("-numero_sequentiel")
            .first()
        )
        if derniere_j is not None:
            debut_defaut = derniere_j.datetime_fin
        else:
            premiere_heure_d_encaissement = Vente.objects.filter(
                statut=Vente.Statut.REGLEE
            ).aggregate(premiere_heure=Min("datetime_encaissement"))["premiere_heure"]
            premiere_heure_d_avance = heure_de_la_premiere_avance_non_cloturee(
                fin_defaut
            )
            heures_connues = []
            if premiere_heure_d_encaissement is not None:
                heures_connues.append(premiere_heure_d_encaissement)
            if premiere_heure_d_avance is not None:
                heures_connues.append(premiere_heure_d_avance)
            if len(heures_connues) > 0:
                debut_defaut = min(heures_connues)
            else:
                debut_defaut = fin_defaut

        # --- Override depuis GET params si presents (heures du lieu)
        # / Override via GET params if present (venue hours)
        datetime_debut = _parse_datetime_param(
            request.GET.get("datetime_debut"), defaut=debut_defaut,
            fuseau_du_lieu=fuseau_du_lieu,
        )
        datetime_fin = _parse_datetime_param(
            request.GET.get("datetime_fin"), defaut=fin_defaut,
            fuseau_du_lieu=fuseau_du_lieu,
        )

        # Garde-fou : si debut > fin, on inverse (typo utilisateur)
        # / Safety: swap if start > end (user typo)
        if datetime_debut > datetime_fin:
            datetime_debut, datetime_fin = datetime_fin, datetime_debut

        # Le mode de lecture de la période (CHANTIER 10 §4.4) :
        # - bornes par défaut = le service en cours, depuis la fin de la dernière J :
        #   mode service (l'argent d'une part déjà comptée par une J n'est pas recompté) ;
        # - une borne saisie = une fenêtre libre : mode calendaire (par les dates des
        #   règlements). Le mode service y compterait mal une part reçue dans la fenêtre
        #   et marquée par une J de la fenêtre.
        # / Default bounds: service mode. A typed bound: calendar mode.
        une_borne_est_saisie = bool(
            request.GET.get("datetime_debut") or request.GET.get("datetime_fin")
        )
        if une_borne_est_saisie:
            mode_de_lecture = MODE_CALENDAIRE
        else:
            mode_de_lecture = MODE_SERVICE

        # Le rapport X du moteur unique : la borne de fin est exclue.
        # / The single engine's X report: the end bound is excluded.
        rapport_x = RapportDesVentes(
            datetime_debut, datetime_fin, mode=mode_de_lecture
        ).rapport_x()

        context = {
            **self.admin_site.each_context(request),
            "title": _("Rapport temps réel"),
            "rapport": rapport_x,
            "sections": sections_pour_affichage(rapport_x),
            "datetime_debut": datetime_debut,
            "datetime_fin": datetime_fin,
            # Format pour input HTML5 datetime-local : 'YYYY-MM-DDTHH:MM', heure du lieu
            # / Format for HTML5 datetime-local input, venue time
            "datetime_debut_input": timezone.localtime(
                datetime_debut, fuseau_du_lieu
            ).strftime("%Y-%m-%dT%H:%M"),
            "datetime_fin_input": timezone.localtime(
                datetime_fin, fuseau_du_lieu
            ).strftime("%Y-%m-%dT%H:%M"),
            # La periode affichee, en heure du lieu
            # / The shown period, venue time
            "datetime_debut_affiche": timezone.localtime(
                datetime_debut, fuseau_du_lieu
            ).strftime("%d/%m/%Y %H:%M"),
            "datetime_fin_affiche": timezone.localtime(
                datetime_fin, fuseau_du_lieu
            ).strftime("%d/%m/%Y %H:%M"),
            "nombre_de_ventes": rapport_x["en_tete"]["nombre_de_ventes"],
            "opts": self.model._meta,
        }
        return render(request, "comptabilite/views/rapport_temps_reel.html", context)

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        """
        Injecte la clôture et les sections de son rapport stocké dans le contexte du
        gabarit. Le rapport n'est jamais recalculé : c'est celui scellé à la clôture.
        / Injects the closure and its stored report's sections into the template.
        """
        extra_context = extra_context or {}
        if object_id:
            from django.shortcuts import get_object_or_404
            cloture = get_object_or_404(ClotureCaisse, pk=object_id)
            extra_context["cloture"] = cloture
            extra_context["sections"] = sections_pour_affichage(cloture.rapport_json)
        return super().changeform_view(request, object_id, form_url, extra_context)

    # --- Permissions : modele immuable ---
    # / Permissions: immutable model

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        # Creation uniquement via Celery ou management command.
        # / Creation only via Celery or management command.
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    # --- Colonnes d'affichage ---
    # / Display columns

    @admin.display(description=_("Chiffre d'affaires TTC"), ordering="total_general")
    def ca_ttc(self, obj):
        return euros_a_la_francaise(obj.total_general)


class ConfigurationDesRapportsForm(ModelForm):
    """
    Le formulaire des réglages des envois, avec un champ en plus : un e-mail à
    ajouter aux destinataires. Il sert pour une personne qui n'a pas encore de compte
    au lieu : l'autocomplétion de `destinataires` ne la trouve pas.
    / The mail settings form, plus one field: an e-mail to add to the recipients,
    for someone the autocomplete cannot find.

    LOCALISATION : comptabilite/admin.py

    Le champ n'est pas un champ du modèle : il est lu par
    `ConfigurationDesRapportsAdmin.save_related`.
    / Not a model field: read by ConfigurationDesRapportsAdmin.save_related.
    """

    ajouter_un_destinataire_par_email = forms.EmailField(
        required=False,
        widget=UnfoldAdminEmailInputWidget(),
        label=_("Ajouter un destinataire par e-mail"),
        help_text=_(
            "Pour une personne introuvable dans la recherche. Son compte est créé "
            "s'il n'existe pas. Aucun mail de confirmation ne lui est envoyé."
        ),
    )

    # Liste vide INDISPENSABLE : les champs viennent de `fields` de l'admin, au moment
    # de la requête. Avec "__all__", Django construirait le champ `destinataires` dès
    # l'import du module. Son queryset (manager de HumanUser) lit
    # `connection.tenant.pk`, absent hors requête : le serveur ne démarre plus.
    # / Empty list REQUIRED: fields come from the admin at request time. "__all__"
    # would build `destinataires` at import, when no tenant is set.
    class Meta:
        model = ConfigurationDesRapports
        fields = []


@admin.register(ConfigurationDesRapports, site=staff_admin_site)
class ConfigurationDesRapportsAdmin(SingletonAdmin):
    """
    Les réglages des envois du lieu : un booléen par mail (récap du matin, rapports
    hebdomadaire, mensuel, annuel, mails immédiats) et la liste des destinataires.
    / The venue's mail settings: one boolean per mail and the recipient list.

    LOCALISATION : comptabilite/admin.py

    Ouverte par le menu « Ventes & comptabilité » (Administration/admin/dashboard.py),
    par le bandeau de la liste des clôtures (changelist_before.html) et par le lien
    « se désabonner » des mails.
    / Opened from the menu, the closure list banner and the mails' unsubscribe link.
    """

    # Mis à None : sinon SingletonModelAdmin impose son gabarit Django et celui
    # d'Unfold n'est pas utilisé (même réglage que ConfigurationAdmin).
    # / Set to None so the Unfold template is used.
    change_form_template = None

    form = ConfigurationDesRapportsForm
    compressed_fields = True
    warn_unsaved_form = True

    fields = (
        "envoyer_le_recap_quotidien",
        "envoyer_le_rapport_hebdomadaire",
        "envoyer_le_rapport_mensuel",
        "envoyer_le_rapport_annuel",
        "notifier_les_propositions_d_evenement",
        "notifier_les_adhesions",
        "notifier_les_reservations",
        "notifier_les_contributions",
        "destinataires",
        "ajouter_un_destinataire_par_email",
    )

    # La recherche passe par HumanUserAdmin (Administration/admin_tenant.py) et ses
    # search_fields : elle ne propose que les personnes du lieu. Le formulaire valide
    # les pk postés contre HumanUser.objects, filtré sur le lieu.
    # / Search goes through HumanUserAdmin: only this venue's people.
    autocomplete_fields = ["destinataires"]

    def save_related(self, request, form, formsets, change):
        """
        Enregistre la liste des destinataires, puis ajoute la personne de l'e-mail
        saisi, si un e-mail a été saisi.
        / Saves the recipient list, then adds the person of the typed e-mail.

        L'ajout se fait APRÈS `super().save_related()` : celui-ci remplace la liste
        par celle du champ `destinataires`. Un ajout fait avant serait effacé.
        / The add runs AFTER super(): it replaces the list with the field's one.

        `get_or_create_user` retrouve le compte ou le crée, et le rattache au lieu.
        `send_mail=False` : aucun mail de confirmation n'est envoyé.
        Il rend None si l'adresse est marquée en erreur (mails qui reviennent).
        / Finds or creates the account, linked to the venue, without any mail.
        Returns None if the address is flagged as failing.
        """
        super().save_related(request, form, formsets, change)

        email_a_ajouter = form.cleaned_data.get("ajouter_un_destinataire_par_email")
        if not email_a_ajouter:
            return

        utilisateur_a_ajouter = get_or_create_user(email_a_ajouter, send_mail=False)
        if utilisateur_a_ajouter is None:
            messages.error(
                request,
                _(
                    "L'adresse %(email)s est en erreur : les mails n'y arrivent pas. "
                    "Elle n'a pas été ajoutée."
                )
                % {"email": email_a_ajouter},
            )
            return

        # `.add()` attend une instance HumanUser ; get_or_create_user rend un
        # TibilletUser. On passe donc la clé primaire.
        # / .add() needs a HumanUser instance: pass the primary key.
        form.instance.destinataires.add(utilisateur_a_ajouter.pk)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        # Le singleton est créé par get_solo() : jamais d'ajout.
        # / The singleton is created by get_solo(): never added.
        return False

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        # Le singleton ne se supprime pas.
        # / The singleton is never deleted.
        return False
