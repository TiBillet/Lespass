"""
L'admin des badges : le module, le menu, l'onglet des fiches des sources, la fiche utilisateur,
les demandes, et le rattrapage.
/ Badges admin: module, sidebar, source pages, user page, requests, catch-up.

LOCALISATION : tests/pytest/test_openbadge_admin.py

Code testé / Tested code : Administration/admin/openbadge.py, Administration/admin/dashboard.py,
Administration/admin_tenant.py (HumanUserAdmin), openbadge/services.py (rattrapage)
Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.6, §5.9)

La Configuration n'est jamais enregistrée : `configuration_modifiee` la change en mémoire.
Chaque test est marqué `django_db` : transaction annulée à la fin.
/ Configuration changed in memory only. Each test is rolled back.

Lancer / Run : make test ARGS="tests/pytest/test_openbadge_admin.py"
"""

import datetime
from unittest import mock

import pytest
from django.test import RequestFactory
from django.utils import timezone
from django_tenants.utils import tenant_context

from fabriques_panier import (
    configuration_modifiee,
    creer_adhesion,
    creer_evenement_avec_tarif,
    creer_ressource_avec_tarif,
    creer_une_adhesion_active,
    creer_utilisateur,
    identifiant_unique,
    taches_celery_enregistrees,
)

pytestmark = pytest.mark.django_db


def creer_un_badge(**autres_champs):
    from openbadge.models import Badge

    return Badge.objects.create(
        nom=f"TEST_badge {identifiant_unique()}", **autres_champs
    )


def requete_d_un_admin(admin_user):
    requete = RequestFactory().get("/admin/")
    requete.user = admin_user
    return requete


def champs_de_la_fiche(admin_du_modele, requete):
    noms_des_champs = []
    for _titre, options_du_bloc in admin_du_modele.get_fieldsets(requete):
        noms_des_champs.extend(options_du_bloc["fields"])
    return noms_des_champs


# ---------------------------------------------------------------------------
# Le module et le menu / Module and sidebar
# ---------------------------------------------------------------------------


def test_le_module_a_sa_carte_dans_le_tableau_de_bord():
    from Administration.admin.dashboard import MODULE_FIELDS

    assert MODULE_FIELDS["module_openbadge"]["slug"] == "openbadge"
    assert MODULE_FIELDS["module_openbadge"]["testid"] == "dashboard-card-openbadge"


@pytest.mark.parametrize("module_allume", [True, False])
def test_la_section_badges_du_menu_suit_le_module(tenant, module_allume):
    from Administration.admin import dashboard

    with tenant_context(tenant), configuration_modifiee(module_openbadge=module_allume):
        sections = dashboard._construire_sections_modules(
            RequestFactory().get("/admin/")
        )

    sections_des_badges = [
        section for section in sections if section.get("_slug") == "openbadge"
    ]
    if not module_allume:
        assert sections_des_badges == []
        return
    liens = [str(page["link"]) for page in sections_des_badges[0]["items"]]
    assert liens == ["/admin/openbadge/badge/", "/admin/openbadge/demandedebadge/"]


# ---------------------------------------------------------------------------
# Les fiches des sources / Source pages
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("module_allume", [True, False])
def test_l_onglet_badges_suit_le_module_sur_les_sept_fiches(
    tenant, admin_user, module_allume
):
    from Administration.admin.openbadge import BadgesADonnerInline
    from Administration.admin.site import staff_admin_site
    from BaseBillet.models import Event, MembershipProduct, PassProduct, TicketProduct
    from booking.models import PlanningBenevole, Resource, TacheBenevole

    modeles_des_sources = [
        TicketProduct,
        PassProduct,
        MembershipProduct,
        Event,
        TacheBenevole,
        PlanningBenevole,
        Resource,
    ]
    with tenant_context(tenant), configuration_modifiee(module_openbadge=module_allume):
        requete = requete_d_un_admin(admin_user)
        for modele in modeles_des_sources:
            admin_du_modele = staff_admin_site._registry[modele]
            onglets_des_badges = [
                inline
                for inline in admin_du_modele.get_inlines(requete, None)
                if issubclass(inline, BadgesADonnerInline)
            ]
            assert len(onglets_des_badges) == (1 if module_allume else 0), (
                modele.__name__
            )
            # Le champ n'est jamais dans le formulaire : il a son onglet.
            # / The field is never in the form: it has its own tab.
            champs = champs_de_la_fiche(admin_du_modele, requete)
            assert "badges_a_donner" not in champs, modele.__name__


def test_la_fiche_affiche_l_onglet_badges_et_son_explication(tenant, admin_client):
    from booking.models import TacheBenevole

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        tache = TacheBenevole.objects.create(name=f"TEST_badge {identifiant_unique()}")
        reponse = admin_client.get(f"/admin/booking/tachebenevole/{tache.pk}/change/")

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    assert 'data-testid="openbadge-explication-de-l-onglet"' in contenu
    assert "La personne entre dans ces groupes quand elle s&#x27;inscrit à cette tâche" in contenu


def test_l_onglet_badges_enregistre_le_badge_choisi(tenant, admin_client):
    from django.forms import inlineformset_factory

    from Administration.admin.openbadge import BadgesDeLaTacheInline
    from booking.models import TacheBenevole

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        tache = TacheBenevole.objects.create(name=f"TEST_badge {identifiant_unique()}")
        badge = creer_un_badge()
        # Le préfixe que Django donne au formset de l'onglet (table de liaison).
        # / The prefix Django gives the tab formset (through table).
        prefixe_du_formset = inlineformset_factory(
            TacheBenevole, BadgesDeLaTacheInline.model, fields=["badge"]
        ).get_default_prefix()

        reponse = admin_client.post(
            f"/admin/booking/tachebenevole/{tache.pk}/change/",
            {
                "name": tache.name,
                "description": "",
                f"{prefixe_du_formset}-TOTAL_FORMS": "1",
                f"{prefixe_du_formset}-INITIAL_FORMS": "0",
                f"{prefixe_du_formset}-MIN_NUM_FORMS": "0",
                f"{prefixe_du_formset}-MAX_NUM_FORMS": "1000",
                f"{prefixe_du_formset}-0-badge": str(badge.pk),
                "_save": "Enregistrer",
            },
        )

        assert reponse.status_code == 302, reponse.content.decode()[:2000]
        assert list(tache.badges_a_donner.all()) == [badge]


# ---------------------------------------------------------------------------
# La fiche utilisateur / The user page
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("module_allume", [True, False])
def test_l_inline_badges_de_la_fiche_utilisateur_suit_le_module(
    tenant, admin_user, module_allume
):
    from Administration.admin.openbadge import AttributionDeBadgeInline
    from Administration.admin.site import staff_admin_site
    from AuthBillet.models import HumanUser

    with tenant_context(tenant), configuration_modifiee(module_openbadge=module_allume):
        admin_des_utilisateurs = staff_admin_site._registry[HumanUser]
        inlines = admin_des_utilisateurs.get_inlines(
            requete_d_un_admin(admin_user), None
        )

    assert (AttributionDeBadgeInline in inlines) is module_allume


# ---------------------------------------------------------------------------
# Les demandes / Requests
# ---------------------------------------------------------------------------


def traiter_les_demandes(nom_de_l_action, demandes, admin_user):
    from Administration.admin.site import staff_admin_site
    from openbadge.models import DemandeDeBadge

    admin_des_demandes = staff_admin_site._registry[DemandeDeBadge]
    with mock.patch("Administration.admin.openbadge.messages"):
        getattr(admin_des_demandes, nom_de_l_action)(
            requete_d_un_admin(admin_user), demandes
        )


def test_accepter_une_demande_donne_le_badge_et_previent_la_personne(
    tenant, admin_user, django_capture_on_commit_callbacks
):
    from fabriques_panier import noms_des_taches
    from openbadge.models import AttributionDeBadge, DemandeDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge(peut_etre_reclame=True)
        personne = creer_utilisateur()
        demande = DemandeDeBadge.objects.create(badge=badge, user=personne)

        with taches_celery_enregistrees() as taches_demandees:
            with django_capture_on_commit_callbacks(execute=True):
                traiter_les_demandes(
                    "accepter_les_demandes",
                    DemandeDeBadge.objects.filter(pk=demande.pk),
                    admin_user,
                )

        demande.refresh_from_db()
        assert demande.statut == DemandeDeBadge.ACCEPTEE
        attribution = AttributionDeBadge.objects.get(badge=badge, user=personne)
        assert attribution.origine == AttributionDeBadge.DEMANDE
        assert "envoyer_le_mail_de_badge_accepte" in noms_des_taches(taches_demandees)


def test_refuser_une_demande_ne_donne_rien(tenant, admin_user):
    from openbadge.models import AttributionDeBadge, DemandeDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge(peut_etre_reclame=True)
        personne = creer_utilisateur()
        demande = DemandeDeBadge.objects.create(badge=badge, user=personne)

        traiter_les_demandes(
            "refuser_les_demandes",
            DemandeDeBadge.objects.filter(pk=demande.pk),
            admin_user,
        )

        demande.refresh_from_db()
        assert demande.statut == DemandeDeBadge.REFUSEE
        assert not AttributionDeBadge.objects.filter(badge=badge).exists()


# ---------------------------------------------------------------------------
# Le rattrapage / Catch-up
# ---------------------------------------------------------------------------


def test_rattrapage_couvre_les_quatre_sources_et_ignore_les_statuts_non_acquis(tenant):
    from BaseBillet.models import (
        Membership,
        PriceSold,
        ProductSold,
        Reservation,
        Ticket,
    )
    from booking.models import (
        BesoinBenevole,
        Booking,
        InscriptionBenevole,
        PlanningBenevole,
        TacheBenevole,
    )
    from openbadge.services import donner_le_badge_aux_personnes_deja_concernees

    with tenant_context(tenant), configuration_modifiee(module_openbadge=False):
        with taches_celery_enregistrees():
            # Le passé : des actions faites quand le module était éteint.
            # / The past: actions done while the module was off.
            badge = creer_un_badge()

            adhesion = creer_adhesion()
            adherent = creer_utilisateur()
            adhesion_payee = creer_une_adhesion_active(adherent, adhesion)
            # « A payé » = last_contribution rempli (critère du rattrapage).
            # / "Has paid" = last_contribution set (the catch-up criterion).
            Membership.objects.filter(pk=adhesion_payee.pk).update(
                last_contribution=timezone.now()
            )
            adhesion.produit.badges_a_donner.add(badge)

            billetterie = creer_evenement_avec_tarif()
            billetterie.evenement.badges_a_donner.add(badge)
            acheteur = creer_utilisateur()
            Reservation.objects.create(
                user_commande=acheteur,
                event=billetterie.evenement,
                status=Reservation.VALID,
            )
            acheteur_pas_encore_paye = creer_utilisateur()
            reservation_non_payee = Reservation.objects.create(
                user_commande=acheteur_pas_encore_paye,
                event=billetterie.evenement,
                status=Reservation.UNPAID,
            )
            produit_vendu, _created = ProductSold.objects.get_or_create(
                product=billetterie.produit, event=billetterie.evenement
            )
            Ticket.objects.create(
                reservation=reservation_non_payee,
                pricesold=PriceSold.objects.create(
                    productsold=produit_vendu,
                    price=billetterie.tarif,
                    prix=billetterie.tarif.prix,
                ),
                status=Ticket.NOT_ACTIV,
            )

            identifiant = identifiant_unique()
            tache = TacheBenevole.objects.create(
                name=f"TEST_badge cuisine {identifiant}"
            )
            tache.badges_a_donner.add(badge)
            planning = PlanningBenevole.objects.create(
                name=f"TEST_badge planning {identifiant}",
                slug=f"test-badge-{identifiant}",
            )
            besoin = BesoinBenevole.objects.create(
                planning=planning,
                tache=tache,
                date=timezone.now().date() + datetime.timedelta(days=5),
                heure_debut=datetime.time(18, 0),
                heure_fin=datetime.time(21, 0),
                nombre_souhaite=2,
            )
            benevole = creer_utilisateur()
            InscriptionBenevole.objects.create(besoin=besoin, user=benevole)

            ressource_et_tarif = creer_ressource_avec_tarif()
            ressource_et_tarif.ressource.badges_a_donner.add(badge)
            personne_de_l_atelier = creer_utilisateur()
            Booking.objects.create(
                resource=ressource_et_tarif.ressource,
                user=personne_de_l_atelier,
                start_datetime=ressource_et_tarif.debut_du_creneau,
                slot_duration_minutes=60,
                slot_count=1,
                status=Booking.PAID_BY_USER,
            )

        # Le module est allumé, puis on clique le bouton.
        # / The module is switched on, then the button is clicked.
        with (
            configuration_modifiee(module_openbadge=True),
            taches_celery_enregistrees(),
        ):
            nombre_de_badges_donnes, nombre_d_envois_relances = (
                donner_le_badge_aux_personnes_deja_concernees(badge)
            )

        detenteurs = set(badge.attributions.values_list("user__email", flat=True))
        assert detenteurs == {
            adherent.email,
            acheteur.email,
            benevole.email,
            personne_de_l_atelier.email,
        }
        assert nombre_de_badges_donnes == 4
        assert nombre_d_envois_relances == 0


def test_second_rattrapage_ne_donne_rien_mais_relance_les_envois(
    tenant, django_capture_on_commit_callbacks
):
    from fabriques_panier import noms_des_taches
    from booking.models import Booking
    from openbadge.services import donner_le_badge_aux_personnes_deja_concernees

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            badge = creer_un_badge()
            ressource_et_tarif = creer_ressource_avec_tarif()
            ressource_et_tarif.ressource.badges_a_donner.add(badge)
            for _numero in range(2):
                Booking.objects.create(
                    resource=ressource_et_tarif.ressource,
                    user=creer_utilisateur(),
                    start_datetime=ressource_et_tarif.debut_du_creneau,
                    slot_duration_minutes=60,
                    slot_count=1,
                    status=Booking.PAID_BY_USER,
                )
            donner_le_badge_aux_personnes_deja_concernees(badge)

        with taches_celery_enregistrees() as taches_demandees:
            with django_capture_on_commit_callbacks(execute=True):
                resultat_du_second_clic = donner_le_badge_aux_personnes_deja_concernees(
                    badge
                )

        assert resultat_du_second_clic == (0, 2)
        assert (
            noms_des_taches(taches_demandees)
            == ["envoyer_le_badge_vers_brevo_et_ghost"] * 2
        )


# ---------------------------------------------------------------------------
# La liste des personnes : filtre « Groupe » et action groupée
# / The people list: "Groupe" filter and bulk action
# ---------------------------------------------------------------------------

URL_DE_LA_LISTE_DES_PERSONNES = "/admin/AuthBillet/humanuser/"
NOM_DE_L_ACTION_DES_GROUPES = "ajouter_ou_retirer_d_un_groupe"


def creer_une_personne_du_lieu(tenant):
    """
    Une personne visible dans la liste de l'admin : HumanUserManager ne montre que les
    comptes dont `client_achat` contient le lieu.
    / A person visible in the admin list (client_achat must hold the venue).
    """
    personne = creer_utilisateur()
    personne.client_achat.add(tenant)
    return personne


@pytest.mark.parametrize("module_allume", [True, False])
def test_le_filtre_et_l_action_des_groupes_suivent_le_module(
    tenant, admin_user, module_allume
):
    from Administration.admin.openbadge import GroupeDeLaPersonneFilter
    from Administration.admin.site import staff_admin_site
    from AuthBillet.models import HumanUser

    with tenant_context(tenant), configuration_modifiee(module_openbadge=module_allume):
        admin_des_personnes = staff_admin_site._registry[HumanUser]
        requete = requete_d_un_admin(admin_user)
        filtres = admin_des_personnes.get_list_filter(requete)
        actions = admin_des_personnes.get_actions(requete)

    assert (GroupeDeLaPersonneFilter in filtres) is module_allume
    assert (NOM_DE_L_ACTION_DES_GROUPES in actions) is module_allume


def test_le_filtre_groupe_ne_garde_que_les_membres_du_groupe(tenant, admin_user):
    """
    Le filtre est appelé directement, sur deux personnes seulement : la liste de l'admin
    est paginée, une personne absente de la page ne prouverait rien.
    / The filter is called directly: the admin list is paginated.
    """
    from Administration.admin.openbadge import GroupeDeLaPersonneFilter
    from Administration.admin.site import staff_admin_site
    from AuthBillet.models import HumanUser
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            groupe = creer_un_badge()
            membre_du_groupe = creer_une_personne_du_lieu(tenant)
            hors_du_groupe = creer_une_personne_du_lieu(tenant)
            AttributionDeBadge.objects.create(badge=groupe, user=membre_du_groupe)

        requete = requete_d_un_admin(admin_user)
        filtre = GroupeDeLaPersonneFilter(
            requete,
            {"groupe": str(groupe.uuid)},
            HumanUser,
            staff_admin_site._registry[HumanUser],
        )
        les_deux_personnes = HumanUser.objects.filter(
            pk__in=[membre_du_groupe.pk, hors_du_groupe.pk]
        )
        personnes_gardees = list(
            filtre.queryset(requete, les_deux_personnes).values_list("pk", flat=True)
        )

    assert personnes_gardees == [membre_du_groupe.pk]


def test_la_liste_des_personnes_s_affiche_avec_le_filtre_groupe(tenant, admin_client):
    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        groupe = creer_un_badge()
        reponse = admin_client.get(
            URL_DE_LA_LISTE_DES_PERSONNES, {"groupe": str(groupe.uuid)}
        )

    assert reponse.status_code == 200
    assert groupe.nom in reponse.content.decode()


def test_l_action_affiche_d_abord_l_ecran_sans_rien_changer(tenant, admin_client):
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        groupe = creer_un_badge()
        personne = creer_une_personne_du_lieu(tenant)

        reponse = admin_client.post(
            URL_DE_LA_LISTE_DES_PERSONNES,
            {
                "action": NOM_DE_L_ACTION_DES_GROUPES,
                "_selected_action": [str(personne.pk)],
            },
        )

        contenu = reponse.content.decode()
        assert reponse.status_code == 200
        assert 'data-testid="openbadge-groupe-ecran"' in contenu
        assert personne.email in contenu
        assert not AttributionDeBadge.objects.filter(badge=groupe).exists()


def test_l_action_ajoute_les_personnes_au_groupe_et_les_envoie_vers_brevo_et_ghost(
    tenant, admin_client, admin_user, django_capture_on_commit_callbacks
):
    from fabriques_panier import noms_des_taches
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        groupe = creer_un_badge()
        premiere_personne = creer_une_personne_du_lieu(tenant)
        seconde_personne = creer_une_personne_du_lieu(tenant)

        with taches_celery_enregistrees() as taches_demandees:
            with django_capture_on_commit_callbacks(execute=True):
                reponse = admin_client.post(
                    URL_DE_LA_LISTE_DES_PERSONNES,
                    {
                        "action": NOM_DE_L_ACTION_DES_GROUPES,
                        "_selected_action": [
                            str(premiere_personne.pk),
                            str(seconde_personne.pk),
                        ],
                        "post": "yes",
                        "groupe": str(groupe.uuid),
                        "operation": "ajouter",
                    },
                )

        assert reponse.status_code == 302, reponse.content.decode()[:2000]
        attributions = AttributionDeBadge.objects.filter(badge=groupe)
        assert sorted(attribution.user_id for attribution in attributions) == sorted(
            [premiere_personne.pk, seconde_personne.pk]
        )
        for attribution in attributions:
            assert attribution.origine == AttributionDeBadge.ADMIN
            assert attribution.attribue_par_id == admin_user.pk
        assert (
            noms_des_taches(taches_demandees)
            == ["envoyer_le_badge_vers_brevo_et_ghost"] * 2
        )


def test_l_action_retire_les_personnes_du_groupe_et_garde_les_autres(
    tenant, admin_client
):
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            groupe = creer_un_badge()
            personne_retiree = creer_une_personne_du_lieu(tenant)
            personne_gardee = creer_une_personne_du_lieu(tenant)
            AttributionDeBadge.objects.create(badge=groupe, user=personne_retiree)
            AttributionDeBadge.objects.create(badge=groupe, user=personne_gardee)

        reponse = admin_client.post(
            URL_DE_LA_LISTE_DES_PERSONNES,
            {
                "action": NOM_DE_L_ACTION_DES_GROUPES,
                "_selected_action": [str(personne_retiree.pk)],
                "post": "yes",
                "groupe": str(groupe.uuid),
                "operation": "retirer",
            },
        )

        assert reponse.status_code == 302, reponse.content.decode()[:2000]
        membres_restants = AttributionDeBadge.objects.filter(badge=groupe)
        assert [attribution.user_id for attribution in membres_restants] == [
            personne_gardee.pk
        ]


def test_l_action_sans_groupe_choisi_revient_a_l_ecran_avec_l_erreur(
    tenant, admin_client
):
    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        personne = creer_une_personne_du_lieu(tenant)

        reponse = admin_client.post(
            URL_DE_LA_LISTE_DES_PERSONNES,
            {
                "action": NOM_DE_L_ACTION_DES_GROUPES,
                "_selected_action": [str(personne.pk)],
                "post": "yes",
                "operation": "ajouter",
            },
        )

    assert reponse.status_code == 200
    assert 'data-testid="openbadge-groupe-erreur-groupe"' in reponse.content.decode()


def test_l_action_sur_toute_la_liste_filtree_garde_la_selection_entiere(
    tenant, admin_client
):
    """
    « Tout sélectionner » : l'écran renvoie `select_across` et l'URL filtrée, pas un pk par
    personne. Le second envoi touche donc toute la liste filtrée, même les personnes hors de
    la page (une seule case cochée ici).
    / "Select all": the screen posts back select_across and the filtered URL.
    """
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            groupe_de_depart = creer_un_badge()
            groupe_d_arrivee = creer_un_badge()
            premiere_personne = creer_une_personne_du_lieu(tenant)
            seconde_personne = creer_une_personne_du_lieu(tenant)
            AttributionDeBadge.objects.create(
                badge=groupe_de_depart, user=premiere_personne
            )
            AttributionDeBadge.objects.create(
                badge=groupe_de_depart, user=seconde_personne
            )

            url_filtree = (
                f"{URL_DE_LA_LISTE_DES_PERSONNES}?groupe={groupe_de_depart.uuid}"
            )
            donnees_de_la_selection = {
                "action": NOM_DE_L_ACTION_DES_GROUPES,
                "_selected_action": [str(premiere_personne.pk)],
                "select_across": "1",
            }
            ecran = admin_client.post(url_filtree, donnees_de_la_selection)
            contenu_de_l_ecran = ecran.content.decode()
            assert 'name="select_across" value="1"' in contenu_de_l_ecran
            assert f'action="{url_filtree}"' in contenu_de_l_ecran

            reponse = admin_client.post(
                url_filtree,
                {
                    **donnees_de_la_selection,
                    "post": "yes",
                    "groupe": str(groupe_d_arrivee.uuid),
                    "operation": "ajouter",
                },
            )

        assert reponse.status_code == 302, reponse.content.decode()[:2000]
        membres_du_groupe_d_arrivee = AttributionDeBadge.objects.filter(
            badge=groupe_d_arrivee
        )
        assert sorted(
            attribution.user_id for attribution in membres_du_groupe_d_arrivee
        ) == sorted([premiere_personne.pk, seconde_personne.pk])


def test_l_ajout_groupe_ignore_les_membres_deja_dans_le_groupe(
    tenant, admin_client, django_capture_on_commit_callbacks
):
    """
    Une personne déjà dans le groupe n'est ni ajoutée une 2e fois, ni renvoyée vers
    Brevo et Ghost : seule la nouvelle personne part.
    / An existing member is neither duplicated nor pushed again.
    """
    from fabriques_panier import noms_des_taches
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            groupe = creer_un_badge()
            deja_membre = creer_une_personne_du_lieu(tenant)
            nouvelle_personne = creer_une_personne_du_lieu(tenant)
            AttributionDeBadge.objects.create(badge=groupe, user=deja_membre)

        with taches_celery_enregistrees() as taches_demandees:
            with django_capture_on_commit_callbacks(execute=True):
                reponse = admin_client.post(
                    URL_DE_LA_LISTE_DES_PERSONNES,
                    {
                        "action": NOM_DE_L_ACTION_DES_GROUPES,
                        "_selected_action": [
                            str(deja_membre.pk),
                            str(nouvelle_personne.pk),
                        ],
                        "post": "yes",
                        "groupe": str(groupe.uuid),
                        "operation": "ajouter",
                    },
                )

        assert reponse.status_code == 302, reponse.content.decode()[:2000]
        assert AttributionDeBadge.objects.filter(badge=groupe, user=deja_membre).count() == 1
        attribution_nouvelle = AttributionDeBadge.objects.get(
            badge=groupe, user=nouvelle_personne
        )
        assert noms_des_taches(taches_demandees) == ["envoyer_le_badge_vers_brevo_et_ghost"]
        assert taches_demandees[0][1] == (str(attribution_nouvelle.uuid),)
