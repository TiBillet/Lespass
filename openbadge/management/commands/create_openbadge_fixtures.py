"""
Données de démonstration de l'app openbadge (badges et valorisation).
/ Demo data for the openbadge app (badges).

LOCALISATION : openbadge/management/commands/create_openbadge_fixtures.py

Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md

Données créées, dans le lieu courant :
- le module « Badges et valorisation » allumé ;
- six badges, chacun relié aux fiches de démo qui le donnent :
  - « Bénévole du festival » : le planning bénévole « Festival » ;
  - « Équipe du bar » : la tâche bénévole « Tenir le bar » (bar associatif et festival) ;
  - « Adhérent·e » : les adhésions associatives de démo ;
  - « Apprenant·e » : l'événement « Journée apprenante » ;
  - « Réparateur·rice » : la ressource « Atelier de réparation » ;
  - « Cuisinier·e » : relié à rien, il peut être demandé dans « Mon compte » ;
- le rattrapage de chaque badge : les bénévoles, adhérent·es et personnes déjà inscrites
  le reçoivent (pastilles sur le planning public) ;
- « Cuisinier·e » donné à la main à Marvin, et une demande en attente d'Arthur.

Une fiche absente du lieu (autre lieu de démo) est ignorée : le badge existe quand même.

La commande est idempotente : get_or_create partout, le rattrapage ne donne jamais deux
fois le même badge. Elle s'appuie sur le contexte tenant de l'appelant.
/ Idempotent. Relies on the caller's tenant context.

Appelée par demo_data_v2, après create_booking_fixtures (les plannings, tâches et
ressources doivent exister). Lancement direct / Direct run:
    docker exec lespass_django poetry run python manage.py shell -c "
    from django_tenants.utils import tenant_context
    from django.core.management import call_command
    from Customers.models import Client
    with tenant_context(Client.objects.get(schema_name='lespass')):
        call_command('create_openbadge_fixtures')
    "
tenant_context, PAS schema_context : les modèles lisent connection.tenant.
/ tenant_context, NOT schema_context.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from AuthBillet.models import TibilletUser
from BaseBillet.models import Configuration, Event, Product
from booking.models import PlanningBenevole, Resource, TacheBenevole
from openbadge.models import AttributionDeBadge, Badge, DemandeDeBadge
from openbadge.services import (
    attribuer_un_badge,
    donner_le_badge_aux_personnes_deja_concernees,
)

# Les adhésions associatives des lieux de démo (fixtures de demo_data_v2).
# / The demo venues' association memberships.
NOMS_DES_ADHESIONS_ASSOCIATIVES_DE_DEMO = [
    "Adhésion associative Tiers Lustre",
    "Adhésion Festival",
    "Adhésion Coeur en or",
    "Adhésion Maison des Communs",
]


class Command(BaseCommand):
    help = "Crée les badges de démonstration (app openbadge) dans le lieu courant."

    def handle(self, *args, **options):
        self._allumer_le_module()

        benevole_du_festival = self._badge(
            "Bénévole du festival",
            "#7B1FA2",
            "A donné un coup de main pendant le festival : installation, bar, accueil ou démontage.",
        )
        equipe_du_bar = self._badge(
            "Équipe du bar",
            "#F9A825",
            "A tenu le bar au moins une fois.",
        )
        adherent = self._badge(
            "Adhérent·e",
            "#2E7D32",
            "Membre de l'association.",
        )
        apprenant = self._badge(
            "Apprenant·e",
            "#1565C0",
            "A participé à une journée apprenante.",
        )
        reparateur = self._badge(
            "Réparateur·rice",
            "#5D4037",
            "A réservé l'atelier de réparation.",
        )
        cuisinier = self._badge(
            "Cuisinier·e",
            "#C62828",
            "Sait tenir une cuisine collective. À demander dans « Mon compte ».",
            peut_etre_reclame=True,
        )

        planning_du_festival = PlanningBenevole.objects.filter(slug="festival").first()
        if planning_du_festival is not None:
            planning_du_festival.badges_a_donner.add(benevole_du_festival)

        for tache_du_bar in TacheBenevole.objects.filter(name="Tenir le bar"):
            tache_du_bar.badges_a_donner.add(equipe_du_bar)

        adhesions_associatives = Product.objects.filter(
            categorie_article=Product.ADHESION,
            name__in=NOMS_DES_ADHESIONS_ASSOCIATIVES_DE_DEMO,
        )
        for adhesion in adhesions_associatives:
            adhesion.badges_a_donner.add(adherent)

        for journee_apprenante in Event.objects.filter(name__startswith="Journée apprenante"):
            journee_apprenante.badges_a_donner.add(apprenant)

        for atelier in Resource.objects.filter(name="Atelier de réparation"):
            atelier.badges_a_donner.add(reparateur)

        # Le rattrapage : les personnes déjà inscrites ou adhérentes reçoivent le badge.
        # / Catch-up: people who already signed up or joined get the badge.
        for badge in [benevole_du_festival, equipe_du_bar, adherent, apprenant, reparateur]:
            with transaction.atomic():
                nombre_de_badges_donnes, _nombre_d_envois_relances = (
                    donner_le_badge_aux_personnes_deja_concernees(badge)
                )
            self.stdout.write(f"  {badge.nom} : {nombre_de_badges_donnes} personne(s) ajoutée(s)")

        self._cuisinier_donne_a_la_main_et_demande(cuisinier)

        self.stdout.write(self.style.SUCCESS("Groupes de démonstration créés."))

    def _allumer_le_module(self):
        """Allume le module « Groupes et reconnaissance ». / Turns the groups module on."""
        configuration = Configuration.get_solo()
        if not configuration.module_openbadge:
            configuration.module_openbadge = True
            configuration.save(update_fields=["module_openbadge"])

    def _badge(self, nom, couleur, description, peut_etre_reclame=False):
        """
        Le badge de ce nom, créé s'il n'existe pas. Un badge existant n'est pas modifié :
        un admin a pu changer sa couleur ou sa description.
        / The badge with this name, created if missing. An existing badge is left alone.
        """
        badge, _badge_vient_d_etre_cree = Badge.objects.get_or_create(
            nom=nom,
            defaults={
                "couleur": couleur,
                "description": description,
                "peut_etre_reclame": peut_etre_reclame,
            },
        )
        return badge

    def _cuisinier_donne_a_la_main_et_demande(self, cuisinier):
        """
        « Cuisinier·e » : donné à la main à Marvin, et demandé par Arthur (en attente).
        Les deux comptes viennent de create_booking_fixtures : absents, on ne fait rien.
        La demande est créée sans mail aux admins : ce sont des données de démo.
        / Given by hand to Marvin, requested by Arthur. No mail is sent.
        """
        marvin = TibilletUser.objects.filter(email="marvin@example.org").first()
        if marvin is not None:
            attribuer_un_badge(
                marvin,
                cuisinier,
                AttributionDeBadge.ADMIN,
                detail_de_l_origine="Données de démonstration",
            )

        arthur = TibilletUser.objects.filter(email="arthur.dent@example.org").first()
        if arthur is None:
            return
        arthur_a_deja_le_badge = AttributionDeBadge.objects.filter(
            badge=cuisinier, user=arthur
        ).exists()
        arthur_a_deja_une_demande_en_attente = DemandeDeBadge.objects.filter(
            badge=cuisinier, user=arthur, statut=DemandeDeBadge.EN_ATTENTE
        ).exists()
        if not arthur_a_deja_le_badge and not arthur_a_deja_une_demande_en_attente:
            DemandeDeBadge.objects.create(badge=cuisinier, user=arthur)
