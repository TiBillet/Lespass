"""
Administration des badges (app openbadge).
/ Admin for the badges (openbadge app).

À l'écran, un Badge s'appelle « groupe » : module « Groupes et reconnaissance ».
Une DemandeDeBadge s'appelle « demande de reconnaissance ». Le code garde le mot « badge ».
/ On screen, a Badge is called "groupe" and a DemandeDeBadge a "demande de reconnaissance".

LOCALISATION : Administration/admin/openbadge.py

Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.6, §5.9)

Ce module est importé par Administration/admin_tenant.py pour son effet de bord :
ses décorateurs @admin.register enregistrent les admins sur staff_admin_site.
INDISPENSABLE : sans BadgeAdmin enregistré (et son search_fields), l'autocomplétion
du champ « Badges à donner » des produits, événements, tâches, plannings et
ressources fait refuser le démarrage de Django (admin.E039).
/ Imported by admin_tenant.py for its side effect. Without BadgeAdmin, the
"Badges à donner" autocomplete makes Django refuse to boot (admin.E039).

- BadgeAdmin : les badges du lieu, leurs détenteurs, le bouton de rattrapage.
- DemandeDeBadgeAdmin : les demandes « Je veux ce badge », à accepter ou refuser.
- AttributionDeBadgeInline : la liste « Badges » de la fiche utilisateur (HumanUserAdmin).
- GroupeDeLaPersonneFilter et afficher_ou_appliquer_le_choix_du_groupe : le filtre « Groupe »
  et l'action groupée « Ajouter ou retirer d'un groupe » de la liste des personnes
  (HumanUserAdmin).
- BadgesADonnerInline et ses classes filles : l'onglet « Badges » des fiches des sources
  (billets, pass, adhésions, événements, tâches, plannings, ressources).
"""

from django import forms
from django.contrib import admin, messages
from django.db import models, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy
from unfold.admin import TabularInline
from unfold.decorators import action, display
from unfold.widgets import (
    UnfoldAdminColorInputWidget,
    UnfoldAdminRadioSelectWidget,
    UnfoldAdminSelectWidget,
)

from Administration.admin.base import ModelAdmin
from Administration.admin.site import staff_admin_site
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from BaseBillet.models import Event, Product
from booking.models import PlanningBenevole, Resource, TacheBenevole
from openbadge.models import AttributionDeBadge, Badge, DemandeDeBadge
from openbadge.services import (
    attribuer_un_badge,
    donner_le_badge_aux_personnes_deja_concernees,
    le_module_openbadge_est_actif,
)


class BadgesADonnerInline(TabularInline):
    """
    L'onglet « Badges » des fiches qui donnent des badges : on y choisit les badges
    donnés automatiquement à la personne. Une ligne = un badge.
    / The "Badges" tab of the pages that give badges. One row = one badge.

    LOCALISATION : Administration/admin/openbadge.py

    C'est un inline sur la table de liaison du champ `badges_a_donner` (ManyToMany).
    Une classe fille par modèle source précise `model` et le texte d'explication.
    Elles sont ajoutées par `inlines_avec_l_onglet_badges`, seulement si le module est
    actif : l'onglet n'existe pas quand le module est éteint.
    Le texte d'explication s'affiche en haut de l'onglet
    (gabarit admin/openbadge/badges_a_donner_before.html).
    / An inline on the M2M through table. One subclass per source model. Added only
    when the module is on.
    """

    tab = True
    extra = 0
    # Pas de titre au-dessus de chaque ligne : il afficherait le nom technique de la
    # table de liaison.
    # / No title above each row: it would show the through table's technical name.
    hide_title = True
    fields = ["badge"]
    # INDISPENSABLE : BadgeAdmin a un search_fields, sinon Django refuse de démarrer.
    # / REQUIRED: BadgeAdmin has search_fields.
    autocomplete_fields = ["badge"]
    verbose_name = pgettext_lazy("openbadge", "Groupe")
    verbose_name_plural = _("Groupes")
    template_before = "admin/openbadge/badges_a_donner_before.html"
    texte_d_explication = ""

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # La table de liaison est créée par Django : sa colonne vers Badge porte le nom
        # technique « badge ». On lui donne le libellé affiché à l'écran : « Groupe ».
        # / The auto-created through table names its column "badge": show "Groupe".
        if db_field.name == "badge":
            kwargs["label"] = pgettext_lazy("openbadge", "Groupe")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class BadgesDuProduitInline(BadgesADonnerInline):
    """Billets, pass et adhésions. / Tickets, passes and memberships."""

    model = Product.badges_a_donner.through
    texte_d_explication = Product._meta.get_field("badges_a_donner").help_text


class BadgesDeLEvenementInline(BadgesADonnerInline):
    model = Event.badges_a_donner.through
    texte_d_explication = Event._meta.get_field("badges_a_donner").help_text


class BadgesDeLaTacheInline(BadgesADonnerInline):
    model = TacheBenevole.badges_a_donner.through
    texte_d_explication = TacheBenevole._meta.get_field("badges_a_donner").help_text


class BadgesDuPlanningInline(BadgesADonnerInline):
    model = PlanningBenevole.badges_a_donner.through
    texte_d_explication = PlanningBenevole._meta.get_field("badges_a_donner").help_text


class BadgesDeLaRessourceInline(BadgesADonnerInline):
    model = Resource.badges_a_donner.through
    texte_d_explication = Resource._meta.get_field("badges_a_donner").help_text


def inlines_avec_l_onglet_badges(inlines_de_la_fiche, inline_des_badges):
    """
    Ajoute l'onglet « Badges » à la fin des inlines d'une fiche, si le module est actif.
    / Appends the "Badges" tab to a page's inlines when the module is on.

    LOCALISATION : Administration/admin/openbadge.py

    Appelée par get_inlines des fiches qui donnent des badges : produits (billet, pass,
    adhésion), événement, tâche, planning de bénévoles, ressource.

    :param inlines_de_la_fiche: les inlines renvoyés par super().get_inlines (liste)
    :param inline_des_badges: la classe fille de BadgesADonnerInline du modèle
    :return: une nouvelle liste (l'attribut `inlines` de la classe n'est pas modifié)
    """
    inlines_avec_les_badges = list(inlines_de_la_fiche)
    if le_module_openbadge_est_actif():
        inlines_avec_les_badges.append(inline_des_badges)
    return inlines_avec_les_badges


class DetenteursDuBadgeInline(TabularInline):
    """
    Les personnes qui ont reçu ce badge, en lecture seule, sur la fiche du badge.
    / The badge holders, read-only, on the badge page.

    LOCALISATION : Administration/admin/openbadge.py

    Un badge se donne ou se retire depuis la fiche de la personne (inline « Badges »
    de HumanUserAdmin), pas d'ici.
    / Badges are given or removed from the person's page, not here.
    """

    model = AttributionDeBadge
    fk_name = "badge"
    tab = True
    extra = 0
    # Pas de titre au-dessus de chaque ligne : il répétait « badge · email ».
    # / No title above each row: it repeated "badge · email".
    hide_title = True
    can_delete = False
    verbose_name = _("Membre")
    verbose_name_plural = _("Membres")
    fields = ["user", "attribue_le", "origine", "detail_de_l_origine"]
    readonly_fields = ["user", "attribue_le", "origine", "detail_de_l_origine"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user")

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


@admin.register(Badge, site=staff_admin_site)
class BadgeAdmin(ModelAdmin):
    """
    Les badges du lieu.
    / The venue's badges.

    LOCALISATION : Administration/admin/openbadge.py
    """

    list_display = ["nom", "pastille", "nombre_de_detenteurs", "peut_etre_reclame"]
    # INDISPENSABLE : l'autocomplétion des champs « Badges à donner » cherche ici.
    # / REQUIRED: the "Badges à donner" autocomplete searches here.
    search_fields = ["nom"]
    fields = [
        "nom",
        "description",
        "couleur",
        "peut_etre_reclame",
        "donne_automatiquement_par",
    ]
    readonly_fields = ["donne_automatiquement_par"]
    inlines = [DetenteursDuBadgeInline]

    actions_detail = ["donner_aux_personnes_deja_concernees"]

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        # Le sélecteur de couleur ne vaut que pour le champ « couleur ». Le nom
        # reste un champ texte.
        # / The colour picker is for the "couleur" field only.
        if db_field.name == "couleur":
            kwargs["widget"] = UnfoldAdminColorInputWidget
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .annotate(nombre_d_attributions=models.Count("attributions"))
        )

    @admin.display(description=_("Couleur"))
    def pastille(self, badge):
        return format_html(
            '<span style="display:inline-block;width:14px;height:14px;border-radius:50%;'
            'background-color:{};" aria-hidden="true"></span>',
            badge.couleur,
        )

    @admin.display(description=_("Membres"), ordering="nombre_d_attributions")
    def nombre_de_detenteurs(self, badge):
        return badge.nombre_d_attributions

    @admin.display(description=_("Ajout automatique depuis"))
    def donne_automatiquement_par(self, badge):
        """
        Les fiches qui donnent ce badge : celles où il est choisi dans l'onglet « Badges ».
        / The pages that give this badge (chosen in their "Badges" tab).

        Une ligne par fiche : son type, puis son nom. Sans lien : un produit s'ouvre
        sur une page différente selon sa catégorie (billet, pass, adhésion).
        / One line per page: its type, then its name. No link.
        """
        if badge.pk is None:
            return "—"
        sources_du_badge = []
        for produit in badge.produits.all():
            sources_du_badge.append((produit.get_categorie_article_display(), produit.name))
        for evenement in badge.evenements.all():
            sources_du_badge.append((_("Événement"), evenement.name))
        for tache in badge.taches_benevoles.all():
            sources_du_badge.append((_("Tâche bénévole"), tache.name))
        for planning in badge.plannings_benevoles.all():
            sources_du_badge.append((_("Planning bénévole"), planning.name))
        for ressource in badge.ressources.all():
            sources_du_badge.append((_("Ressource"), ressource.name))

        if not sources_du_badge:
            return _(
                "Aucune fiche pour l'instant. Choisissez ce groupe dans l'onglet « Groupes » "
                "d'un événement, d'un produit, d'une tâche, d'un planning ou d'une ressource."
            )
        return format_html_join(
            format_html("<br>"),
            "<strong>{}</strong> : {}",
            sources_du_badge,
        )

    @action(
        description=_("Ajouter les personnes déjà concernées"),
        url_path="donner-aux-personnes-deja-concernees",
        permissions=["custom_actions_detail"],
    )
    def donner_aux_personnes_deja_concernees(self, request, object_id):
        """
        Le rattrapage : donne le badge à toutes les personnes qui ont déjà fait une
        action liée à ce badge, et relance l'envoi vers Brevo et Ghost des détenteurs.
        / Catch-up: gives the badge to everyone who already did a linked action.

        Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.9)
        """
        badge = Badge.objects.get(pk=object_id)
        with transaction.atomic():
            nombre_de_badges_donnes, nombre_d_envois_relances = (
                donner_le_badge_aux_personnes_deja_concernees(badge)
            )
        messages.success(
            request,
            _(
                "%(donnes)s personne(s) ajoutée(s) au groupe. %(relances)s envoi(s) vers Brevo et Ghost relancé(s)."
            )
            % {"donnes": nombre_de_badges_donnes, "relances": nombre_d_envois_relances},
        )
        return redirect(reverse("staff_admin:openbadge_badge_change", args=[object_id]))

    def has_custom_actions_detail_permission(self, request, object_id=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class StatutDeLaDemandeFilter(admin.SimpleListFilter):
    """
    Filtre « Statut », sur « En attente » par défaut : ce sont les demandes à traiter.
    / "Status" filter, "Pending" by default.
    """

    title = _("Statut")
    parameter_name = "statut"

    def lookups(self, request, model_admin):
        return [
            (DemandeDeBadge.EN_ATTENTE, _("En attente")),
            (DemandeDeBadge.ACCEPTEE, _("Acceptées")),
            (DemandeDeBadge.REFUSEE, _("Refusées")),
            ("toutes", _("Toutes")),
        ]

    def value(self):
        valeur_choisie = super().value()
        if valeur_choisie is None:
            return DemandeDeBadge.EN_ATTENTE
        return valeur_choisie

    def choices(self, changelist):
        # Sans ce choix explicite, Django ajouterait « Tout » qui renvoie au défaut.
        # / Without this, Django's "All" would fall back to the default.
        for valeur, libelle in self.lookup_choices:
            yield {
                "selected": self.value() == valeur,
                "query_string": changelist.get_query_string(
                    {self.parameter_name: valeur}
                ),
                "display": libelle,
            }

    def queryset(self, request, queryset):
        if self.value() == "toutes":
            return queryset
        return queryset.filter(statut=self.value())


@admin.register(DemandeDeBadge, site=staff_admin_site)
class DemandeDeBadgeAdmin(ModelAdmin):
    """
    Les demandes « Je veux ce badge ». L'admin les accepte ou les refuse en lot.
    / "I want this badge" requests, accepted or refused in bulk.

    LOCALISATION : Administration/admin/openbadge.py
    """

    list_display = ["user", "badge", "created_at", "statut_en_pastille", "traitee_par"]
    list_filter = [StatutDeLaDemandeFilter, "badge"]
    search_fields = ["user__email", "user__first_name", "user__last_name", "badge__nom"]
    readonly_fields = [
        "user",
        "badge",
        "created_at",
        "statut",
        "traitee_le",
        "traitee_par",
    ]
    fields = ["user", "badge", "created_at", "statut", "traitee_le", "traitee_par"]
    actions = ["accepter_les_demandes", "refuser_les_demandes"]

    def get_queryset(self, request):
        return (
            super().get_queryset(request).select_related("user", "badge", "traitee_par")
        )

    @display(
        description=_("Statut"),
        ordering="statut",
        label={
            DemandeDeBadge.EN_ATTENTE: "warning",
            DemandeDeBadge.ACCEPTEE: "success",
            DemandeDeBadge.REFUSEE: "danger",
        },
    )
    def statut_en_pastille(self, demande):
        # (code, libellé) : Unfold choisit la couleur avec le code, affiche le libellé.
        # / (code, label): Unfold picks the colour from the code, shows the label.
        return demande.statut, demande.get_statut_display()

    @admin.action(description=_("Accepter les demandes sélectionnées"))
    def accepter_les_demandes(self, request, queryset):
        """
        Donne le badge à chaque personne, et la prévient par mail.
        Les demandes déjà traitées sont ignorées.
        / Gives the badge and mails the person. Already handled requests are skipped.
        """
        from openbadge.tasks import envoyer_le_mail_de_badge_accepte

        nombre_de_demandes_acceptees = 0
        demandes_en_attente = queryset.filter(
            statut=DemandeDeBadge.EN_ATTENTE
        ).select_related("badge", "user")
        with transaction.atomic():
            for demande in demandes_en_attente:
                attribuer_un_badge(
                    demande.user,
                    demande.badge,
                    AttributionDeBadge.DEMANDE,
                    detail_de_l_origine=str(_("Demande acceptée")),
                    attribue_par=request.user,
                )
                demande.statut = DemandeDeBadge.ACCEPTEE
                demande.traitee_le = timezone.now()
                demande.traitee_par = request.user
                demande.save(update_fields=["statut", "traitee_le", "traitee_par"])

                uuid_de_la_demande = str(demande.uuid)
                transaction.on_commit(
                    lambda uuid_a_envoyer=uuid_de_la_demande: (
                        envoyer_le_mail_de_badge_accepte.delay(uuid_a_envoyer)
                    )
                )
                nombre_de_demandes_acceptees += 1

        messages.success(
            request,
            _("%(nombre)s demande(s) acceptée(s).")
            % {"nombre": nombre_de_demandes_acceptees},
        )

    @admin.action(description=_("Refuser les demandes sélectionnées"))
    def refuser_les_demandes(self, request, queryset):
        """
        Refuse les demandes. Aucun mail n'est envoyé.
        / Refuses the requests. No mail is sent.
        """
        nombre_de_demandes_refusees = queryset.filter(
            statut=DemandeDeBadge.EN_ATTENTE
        ).update(
            statut=DemandeDeBadge.REFUSEE,
            traitee_le=timezone.now(),
            traitee_par=request.user,
        )
        messages.success(
            request,
            _("%(nombre)s demande(s) refusée(s).")
            % {"nombre": nombre_de_demandes_refusees},
        )

    def has_add_permission(self, request):
        # Une demande naît dans « Mon compte », jamais dans l'admin.
        # / A request is born in "My account", never in the admin.
        return False

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class AttributionDeBadgeInline(TabularInline):
    """
    L'onglet « Badges » de la fiche utilisateur : on y ajoute ou retire un badge à la main.
    / The "Badges" tab of the user page: add or remove a badge by hand.

    LOCALISATION : Administration/admin/openbadge.py

    Utilisée par HumanUserAdmin.get_inlines (Administration/admin_tenant.py), seulement
    si le module est actif. Une ligne ajoutée ici reçoit l'origine ADMIN et
    attribue_par = l'admin, dans HumanUserAdmin.save_formset.
    Le retrait ne touche ni Brevo ni Ghost : il se fait à la main chez eux (spec §2).
    / Used by HumanUserAdmin.get_inlines when the module is on.
    """

    model = AttributionDeBadge
    # INDISPENSABLE : le modèle a deux FK vers l'utilisateur (user et attribue_par).
    # Sans fk_name, Django refuse de démarrer (admin.E202).
    # / REQUIRED: two FKs to the user model.
    fk_name = "user"
    tab = True
    extra = 0
    template_before = "admin/openbadge/badges_a_donner_before.html"
    texte_d_explication = _(
        "Un groupe ajouté ici est ajouté par vous. Le retirer ne retire rien chez Brevo "
        "ni chez Ghost : faites-le aussi à la main chez eux."
    )
    # Pas de titre au-dessus de chaque ligne : il répétait « badge · email ».
    # / No title above each row: it repeated "badge · email".
    hide_title = True
    verbose_name = pgettext_lazy("openbadge", "Groupe")
    verbose_name_plural = _("Groupes")
    fields = ["badge", "attribue_le", "origine", "detail_de_l_origine", "attribue_par"]
    readonly_fields = ["attribue_le", "origine", "detail_de_l_origine", "attribue_par"]
    autocomplete_fields = ["badge"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("badge", "attribue_par")

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        # Une attribution ne se modifie pas : on la retire, puis on en ajoute une autre.
        # / An award is not edited: remove it, then add another.
        return False

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# ---------------------------------------------------------------------------
# La liste des personnes : filtre « Groupe » et action groupée
# / The people list: "Groupe" filter and bulk action
# ---------------------------------------------------------------------------


class GroupeDeLaPersonneFilter(admin.SimpleListFilter):
    """
    Le filtre « Groupe » de la liste des personnes : ne garde que les membres d'un groupe.
    / The "Groupe" filter of the people list: keeps only the members of one group.

    LOCALISATION : Administration/admin/openbadge.py

    Ajouté par HumanUserAdmin.get_list_filter (Administration/admin_tenant.py), seulement
    si le module est actif. La relation `attributions_de_badges` part du compte (schéma
    public) vers une table du lieu : elle ne marche que dans le schéma d'un lieu, ce qui
    est toujours le cas dans l'admin.
    / Added by HumanUserAdmin.get_list_filter when the module is on.
    """

    title = pgettext_lazy("openbadge", "Groupe")
    parameter_name = "groupe"

    def lookups(self, request, model_admin):
        choix_des_groupes = []
        for groupe in Badge.objects.all():
            choix_des_groupes.append((str(groupe.uuid), groupe.nom))
        return choix_des_groupes

    def queryset(self, request, queryset):
        uuid_du_groupe_choisi = self.value()
        if uuid_du_groupe_choisi is None:
            return queryset
        # Une seule attribution par groupe et par personne (contrainte du modèle) :
        # pas de doublon, donc pas besoin de distinct().
        # / One award per group and person: no duplicates, no distinct() needed.
        return queryset.filter(
            attributions_de_badges__badge__uuid=uuid_du_groupe_choisi
        )


class FormulaireDuChoixDuGroupe(forms.Form):
    """
    Le formulaire de l'écran « Ajouter ou retirer d'un groupe » : le groupe, et l'opération.
    / The form of the "Add to or remove from a group" screen.

    LOCALISATION : Administration/admin/openbadge.py

    Un Form Django, et pas un serializer : c'est le seul mécanisme de l'admin.
    / A Django Form: the only mechanism available in the admin.
    """

    AJOUTER = "ajouter"
    RETIRER = "retirer"

    groupe = forms.ModelChoiceField(
        queryset=Badge.objects.all(),
        label=pgettext_lazy("openbadge", "Groupe"),
        required=True,
        widget=UnfoldAdminSelectWidget(
            attrs={"data-testid": "openbadge-choix-du-groupe"}
        ),
    )

    operation = forms.ChoiceField(
        label=_("Opération"),
        choices=[
            (AJOUTER, _("Ajouter les personnes au groupe")),
            (RETIRER, _("Retirer les personnes du groupe")),
        ],
        initial=AJOUTER,
        required=True,
        widget=UnfoldAdminRadioSelectWidget(
            attrs={"data-testid": "openbadge-choix-de-l-operation"}
        ),
    )


# Nombre maximal d'emails listés sur l'écran. Au-delà, on écrit « et N autres ».
# Une sélection de « toute la liste » peut compter des milliers de personnes.
# / Max emails listed on the screen. A "select all" can hold thousands of people.
NOMBRE_D_EMAILS_AFFICHES_SUR_L_ECRAN = 20


def afficher_ou_appliquer_le_choix_du_groupe(model_admin, request, queryset):
    """
    L'action groupée « Ajouter ou retirer d'un groupe » de la liste des personnes.
    / The "Add to or remove from a group" bulk action of the people list.

    LOCALISATION : Administration/admin/openbadge.py
    Gabarit : Administration/templates/admin/openbadge/choisir_le_groupe.html

    Appelée par HumanUserAdmin.ajouter_ou_retirer_d_un_groupe (Administration/admin_tenant.py).
    Fonction hors de la classe : Unfold enveloppe les méthodes d'un ModelAdmin.

    FLUX (comme la confirmation de suppression de Django) :
    1. 1er POST de la liste (l'admin lance l'action) : l'écran est rendu, rien ne change ;
    2. 2e POST de l'écran (`post=yes`) : formulaire valide → ajout ou retrait, message, et
       retour à la liste ; formulaire refusé → l'écran revient, avec l'erreur.

    Ajouter : un bulk_create des personnes absentes du groupe (origine ADMIN, attribue_par =
    l'admin), puis, après le commit, la tâche d'envoi vers Brevo et Ghost pour chacune
    (bulk_create n'envoie pas le post_save habituel). Une personne déjà dans le groupe ne
    change pas. Le module est forcément actif : l'action n'existe pas sinon (get_actions).
    Retirer : les attributions sont supprimées, quelle que soit leur origine, comme dans
    l'onglet de la fiche. Rien n'est retiré chez Brevo ni chez Ghost.
    / Add: one award per person, pushed by the post_save signal. Remove: awards are deleted,
    nothing is removed from Brevo or Ghost.

    :param model_admin: HumanUserAdmin
    :param request: la requête de l'action
    :param queryset: les personnes cochées
    :return: la réponse de l'écran, ou None pour revenir à la liste
    """
    from openbadge.tasks import envoyer_le_badge_vers_brevo_et_ghost

    confirmation_envoyee = request.POST.get("post") == "yes"
    if confirmation_envoyee:
        formulaire = FormulaireDuChoixDuGroupe(request.POST)
    else:
        formulaire = FormulaireDuChoixDuGroupe()

    pks_des_personnes = list(queryset.values_list("pk", flat=True))

    if confirmation_envoyee and formulaire.is_valid():
        groupe_choisi = formulaire.cleaned_data["groupe"]
        operation_choisie = formulaire.cleaned_data["operation"]

        if operation_choisie == FormulaireDuChoixDuGroupe.AJOUTER:
            # En une seule fois, pas une requête par personne : « tout sélectionner » peut
            # porter sur des milliers de personnes, et la requête HTTP doit finir avant le
            # délai de gunicorn. Une requête pour savoir qui est déjà dans le groupe, puis
            # un bulk_create des autres.
            # / In bulk, not one query per person: "select all" can mean thousands.
            uuids_des_membres_deja_dans_le_groupe = set(
                AttributionDeBadge.objects.filter(
                    badge=groupe_choisi, user__pk__in=pks_des_personnes
                ).values_list("user_id", flat=True)
            )
            nouvelles_attributions = []
            for pk_de_la_personne in pks_des_personnes:
                if pk_de_la_personne in uuids_des_membres_deja_dans_le_groupe:
                    continue
                nouvelles_attributions.append(
                    AttributionDeBadge(
                        badge=groupe_choisi,
                        user_id=pk_de_la_personne,
                        origine=AttributionDeBadge.ADMIN,
                        attribue_par=request.user,
                    )
                )

            with transaction.atomic():
                AttributionDeBadge.objects.bulk_create(nouvelles_attributions, batch_size=500)
                # INDISPENSABLE : bulk_create n'envoie pas le post_save qui, d'habitude,
                # pousse la personne vers Brevo et Ghost (openbadge/signals.py). On lance
                # donc ici la même tâche, après le commit, pour chaque nouvelle personne.
                # / bulk_create sends no post_save: start the Brevo/Ghost push here, on commit.
                for attribution in nouvelles_attributions:
                    uuid_en_texte = str(attribution.uuid)
                    transaction.on_commit(
                        lambda uuid_a_envoyer=uuid_en_texte: (
                            envoyer_le_badge_vers_brevo_et_ghost.delay(uuid_a_envoyer)
                        )
                    )
            nombre_de_personnes_ajoutees = len(nouvelles_attributions)
            messages.success(
                request,
                _("%(nombre)s personne(s) ajoutée(s) au groupe « %(groupe)s ».")
                % {"nombre": nombre_de_personnes_ajoutees, "groupe": groupe_choisi.nom},
            )
            return None

        nombre_de_lignes_supprimees, _detail_par_modele = (
            AttributionDeBadge.objects.filter(
                badge=groupe_choisi, user__pk__in=pks_des_personnes
            ).delete()
        )
        messages.success(
            request,
            _(
                "%(nombre)s personne(s) retirée(s) du groupe « %(groupe)s ». "
                "Rien n'est retiré chez Brevo ni chez Ghost : faites-le aussi à la main chez eux."
            )
            % {"nombre": nombre_de_lignes_supprimees, "groupe": groupe_choisi.nom},
        )
        return None

    emails_affiches = list(
        queryset.order_by("email").values_list("email", flat=True)[
            :NOMBRE_D_EMAILS_AFFICHES_SUR_L_ECRAN
        ]
    )
    nombre_de_personnes_non_affichees = len(pks_des_personnes) - len(emails_affiches)

    options_du_modele = model_admin.model._meta
    url_de_la_liste = reverse(
        f"{model_admin.admin_site.name}:{options_du_modele.app_label}_{options_du_modele.model_name}_changelist"
    )
    contexte_de_l_ecran = {
        **model_admin.admin_site.each_context(request),
        "title": _("Ajouter ou retirer d'un groupe"),
        "opts": options_du_modele,
        "form": formulaire,
        # L'écran renvoie à la liste la sélection telle qu'elle est arrivée : les cases
        # cochées, `select_across` (« tout sélectionner ») et l'URL avec les filtres.
        # Django refait alors le même queryset. INDISPENSABLE : réécrire un pk par
        # personne dépasserait la limite de 1000 champs d'un POST
        # (DATA_UPLOAD_MAX_NUMBER_FIELDS) dès qu'on sélectionne toute une grande liste.
        # / The screen posts the selection back as it came: ticked boxes, select_across
        # and the filtered URL. One pk per person would exceed the 1000-field POST limit.
        "nom_de_l_action": request.POST.get("action", ""),
        "cases_cochees": request.POST.getlist("_selected_action"),
        "selection_de_toute_la_liste": request.POST.get("select_across", "0"),
        "url_de_l_envoi": request.get_full_path(),
        "nombre_de_personnes_cochees": len(pks_des_personnes),
        "emails_affiches": emails_affiches,
        "nombre_de_personnes_non_affichees": nombre_de_personnes_non_affichees,
        "url_de_la_liste": url_de_la_liste,
    }
    return render(
        request, "admin/openbadge/choisir_le_groupe.html", contexte_de_l_ecran
    )
